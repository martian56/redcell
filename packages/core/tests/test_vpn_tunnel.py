import base64
import secrets

import pytest
from redcell_core.engine.execution import ExecResult, vpn_run_args
from redcell_core.engine.vpn import (
    KILL_METRIC,
    PIN_METRIC,
    VpnError,
    VpnSpec,
    VpnTunnel,
    last_useful_line,
    parse_openvpn_pushed_dns,
    parse_routes,
    redact,
    wireguard_ipv4_only,
)

PASSWORD = secrets.token_hex(12)
WG_PRIV = base64.b64encode(b"\x07" * 32).decode()
WG_PUB = base64.b64encode(b"\x08" * 32).decode()

OVPN_LOG_OK = (
    "2026-12-19 10:00:00 OpenVPN 2.7.10 x86_64-pc-linux-gnu\n"
    "2026-12-19 10:00:01 TCP/UDP: Preserving recently used remote address: [AF_INET]203.0.113.10:1337\n"
    "2026-12-19 10:00:01 UDPv4 link remote: [AF_INET]203.0.113.10:1337\n"
    "2026-12-19 10:00:02 [htb] Peer Connection Initiated with [AF_INET]203.0.113.10:1337\n"
    "2026-12-19 10:00:03 Initialization Sequence Completed\n"
)


class FakeContainer:
    supports_vpn = True
    kind = "local-docker"

    def __init__(self, *, client=True, tun=True, net_admin=True, mode="ok", polls_until_up=2,
                 ipv6=True, handshake=True, ovpn_log=None, push_log=None):
        self.client, self.tun, self.net_admin = client, tun, net_admin
        self.mode = mode
        self.polls_until_up = polls_until_up
        self.ipv6 = ipv6
        self.handshake = handshake
        self.ovpn_log = ovpn_log
        self.push_log = push_log
        self.files: dict[str, bytes] = {}
        self.scripts: list[str] = []
        self.alive = False
        self.iface = False
        self.polls = 0
        self.wg_hs = 0
        self.now = 1_000_000

    async def write_secret(self, path, data):
        self.files[path] = data

    async def run(self, script, on_output=None):
        self.scripts.append(script)
        if "PREFLIGHT_DONE" in script:
            out = []
            if not self.client:
                out.append("NO_CLIENT")
            if not self.tun:
                out.append("NO_TUN")
            elif not self.net_admin:
                out.append("NO_NET_ADMIN")
            out += ["GW default via 172.17.0.1 dev eth0", f"V6 {0 if self.ipv6 else 1}", "PREFLIGHT_DONE"]
            return ExecResult(0, "\n".join(out))
        if "openvpn --config" in script:
            self.polls = 0
            self.alive = self.mode != "badopt"
            if self.mode == "badopt":
                return ExecResult(0, "Options error: Unrecognized option or missing parameter(s) in "
                                     "/run/rcvpn/client.ovpn:12: bogus-opt\nEXIT=1")
            return ExecResult(0, "EXIT=0")
        if "echo @@PID" in script:
            self.polls += 1
            log = "2026-12-19 10:00:00 OpenVPN 2.7.10\n"
            if self.mode == "auth":
                log += "2026-12-19 10:00:03 AUTH: Received control message: AUTH_FAILED\n"
            elif self.mode == "exit":
                self.alive = self.polls < 2
                log += ("2026-12-19 10:00:02 RESOLVE: Cannot resolve host address: nope.invalid:1194 "
                        f"(Name or service not known) user {PASSWORD}\n")
                log += "2026-12-19 10:00:03 Exiting due to fatal error\n"
            elif self.mode == "ok" and self.polls >= self.polls_until_up:
                self.iface = True
                log = self.ovpn_log if self.ovpn_log is not None else OVPN_LOG_OK
            else:
                log += "2026-12-19 10:00:02 UDPv4 link remote: [AF_INET]203.0.113.10:1337\n"
            addr = "5: rcvpn0    inet 10.10.14.7/23 scope global rcvpn0\n" if self.iface else ""
            alive = "ALIVE\n" if self.alive else ""
            return ExecResult(0, f"{addr}@@PID\n{alive}@@LOG\n{log}")
        if "wg-quick up" in script:
            self.iface = self.mode != "wgfail"
            if self.mode == "wgfail":
                return ExecResult(0, "EXIT=1\n[#] ip link add rcwg0 type wireguard\nRTNETLINK answers: "
                                     "Operation not supported\nUnable to access interface: Protocol not supported")
            return ExecResult(0, "EXIT=0\n[#] ip link add rcwg0 type wireguard\n[#] wg setconf rcwg0 /dev/fd/63")
        if "latest-handshakes" in script and "NOW" not in script:
            if self.handshake:
                self.wg_hs = self.now - 5
            return ExecResult(0, f"{WG_PUB}\t{self.wg_hs}\n")
        if "endpoints" in script:
            return ExecResult(0, f"{WG_PUB}\t198.51.100.7:51820\n")
        if "@@ROUTES" in script:
            if self.mode.startswith("wg"):
                return ExecResult(0, "9: rcwg0    inet 10.66.0.2/32 scope global rcwg0\n@@ROUTES\n"
                                     "10.66.0.0/24 dev rcwg0 scope link\n"
                                     "default dev rcwg0 table 51820 scope link\n"
                                     "local 10.66.0.2 dev rcwg0 table local proto kernel scope host src 10.66.0.2\n")
            return ExecResult(0, "5: rcvpn0    inet 10.10.14.7/23 scope global rcvpn0\n@@ROUTES\n"
                                 "10.10.10.0/23 via 10.10.14.1 dev rcvpn0\n"
                                 "10.10.14.0/23 dev rcvpn0 proto kernel scope link src 10.10.14.7\n"
                                 "10.129.0.0/16 via 10.10.14.1 dev rcvpn0\n"
                                 "broadcast 10.10.15.255 dev rcvpn0 table local proto kernel scope link\n")
        if 'print "ADDR "' in script:
            out = "ADDR 10.10.14.7/23\n" if self.iface else ""
            if "openvpn.pid" in script:
                out += "ALIVE\n" if self.alive else ""
            else:
                out += f"HS {self.wg_hs}\nNOW {self.now}\n"
            return ExecResult(0, out)
        if "grep 'PUSH_REPLY'" in script:
            return ExecResult(0, self.push_log or "")
        if "pkill -x openvpn" in script or "wg-quick down" in script:
            self.alive = False
            self.iface = False
            return ExecResult(0, "")
        return ExecResult(0, "")

    def killswitch(self):
        return [s for s in self.scripts if "unreachable" in s or "via 172.17.0.1" in s]


def _ovpn_spec(**kw):
    return VpnSpec(profile_id="vpn-1", name="htb", kind="openvpn",
                   config="client\nremote edge.example 1337\n<ca>\nX\n</ca>\n",
                   username=kw.get("username", "operator"), password=kw.get("password", PASSWORD),
                   summary=kw.get("summary", {"needs_credentials": True, "remote_host": "edge.example"}))


def _wg_spec(config=None, summary=None):
    config = config or (f"[Interface]\nPrivateKey = {WG_PRIV}\nAddress = 10.66.0.2/32, fd00::2/128\n\n"
                        f"[Peer]\nPublicKey = {WG_PUB}\nAllowedIPs = 10.66.0.0/24, ::/0\n"
                        "Endpoint = vpn.example:51820\n")
    return VpnSpec(profile_id="vpn-2", name="lab-wg", kind="wireguard", config=config,
                   summary=summary or {"remote_host": "vpn.example", "remote_port": 51820, "dns": ["10.66.0.1"]})


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    async def sleep(self, d):
        self.t += d


def _tunnel(container, spec, timeout=10.0):
    clock = Clock()
    return VpnTunnel(container, spec, connect_timeout=timeout, poll=1.0, sleep=clock.sleep, clock=clock)


async def test_openvpn_connects_records_tunnel_and_routes_and_installs_kill_switch():
    c = FakeContainer()
    t = _tunnel(c, _ovpn_spec())
    await t.connect()
    assert t.status == "connected"
    assert t.interface == "rcvpn0"
    assert t.tunnel_ip == "10.10.14.7"
    assert t.routes == ["10.10.10.0/23", "10.10.14.0/23", "10.129.0.0/16"]
    assert t.endpoint_ip == "203.0.113.10"
    cmd = next(s for s in c.scripts if "openvpn --config" in s)
    assert "--script-security 1" in cmd and "--auth-user-pass /run/rcvpn/auth" in cmd
    assert "--dev rcvpn0 --dev-type tun" in cmd and "--daemon" in cmd
    assert PASSWORD not in cmd
    assert c.files["/run/rcvpn/auth"] == f"operator\n{PASSWORD}\n".encode()
    ks = " ".join(c.killswitch())
    assert f"ip route replace 203.0.113.10/32 via 172.17.0.1 dev eth0 metric {PIN_METRIC}" in ks
    for dst in ("10.10.10.0/23", "10.10.14.0/23", "10.129.0.0/16"):
        assert f"ip route replace unreachable {dst} metric {KILL_METRIC}" in ks
    state = t.state()
    assert state["status"] == "connected" and state["tunnel_ip"] == "10.10.14.7"
    assert any(s.startswith("rm -f /run/rcvpn/client.ovpn /run/rcvpn/auth") for s in c.scripts)


async def test_openvpn_without_credentials_does_not_pass_an_auth_file():
    c = FakeContainer()
    t = _tunnel(c, _ovpn_spec(username=None, password=None, summary={"needs_credentials": False}))
    await t.connect()
    cmd = next(s for s in c.scripts if "openvpn --config" in s)
    assert "--auth-user-pass" not in cmd
    assert "/run/rcvpn/auth" not in c.files


async def test_bad_credentials_fail_with_a_plain_message():
    c = FakeContainer(mode="auth")
    t = _tunnel(c, _ovpn_spec())
    with pytest.raises(VpnError, match="rejected the username or password"):
        await t.connect()
    assert t.status == "failed"
    assert any("pkill -x openvpn" in s for s in c.scripts[-2:])


async def test_timeout_reports_the_last_useful_client_line():
    c = FakeContainer(mode="hang")
    t = _tunnel(c, _ovpn_spec(), timeout=5)
    with pytest.raises(VpnError) as exc:
        await t.connect()
    msg = str(exc.value)
    assert "did not come up within 5 seconds" in msg
    assert "UDPv4 link remote" in msg


async def test_client_exit_reports_the_error_line_with_secrets_redacted():
    c = FakeContainer(mode="exit")
    t = _tunnel(c, _ovpn_spec())
    with pytest.raises(VpnError) as exc:
        await t.connect()
    msg = str(exc.value)
    assert "Cannot resolve host address" in msg or "Exiting due to fatal error" in msg
    assert PASSWORD not in msg


async def test_option_errors_surface_before_the_daemon_starts():
    c = FakeContainer(mode="badopt")
    t = _tunnel(c, _ovpn_spec())
    with pytest.raises(VpnError, match="bogus-opt"):
        await t.connect()


@pytest.mark.parametrize("flags,word", [
    ({"client": False}, "does not include the OpenVPN client"),
    ({"tun": False}, "/dev/net/tun"),
    ({"net_admin": False}, "NET_ADMIN"),
])
async def test_preflight_failures_are_readable(flags, word):
    c = FakeContainer(**flags)
    t = _tunnel(c, _ovpn_spec())
    with pytest.raises(VpnError) as exc:
        await t.connect()
    assert word in str(exc.value)
    assert not any("openvpn --config" in s for s in c.scripts)


async def test_dropped_openvpn_tunnel_is_detected_and_reconnects():
    c = FakeContainer()
    t = _tunnel(c, _ovpn_spec())
    await t.connect()
    assert await t.healthy() == (True, "")
    c.alive = False
    ok, reason = await t.healthy()
    assert not ok and "stopped" in reason
    c.iface = False
    ok, reason = await t.healthy()
    assert not ok and "rcvpn0 is gone" in reason
    await t.reconnect()
    assert t.status == "connected"
    assert await t.healthy() == (True, "")


async def test_disconnect_wipes_secrets_and_restores_dns():
    c = FakeContainer()
    t = _tunnel(c, _ovpn_spec())
    await t.connect()
    await t.disconnect()
    assert t.status == "disconnected"
    assert any("rm -rf /run/rcvpn" in s for s in c.scripts)


async def test_wireguard_connects_with_keepalive_dns_and_policy_table_kill_switch():
    c = FakeContainer(mode="wg")
    t = _tunnel(c, _wg_spec())
    await t.connect()
    assert t.interface == "rcwg0"
    assert t.tunnel_ip == "10.66.0.2"
    assert t.routes == ["10.66.0.0/24", "0.0.0.0/0"]
    assert t.endpoint_ip == "198.51.100.7"
    conf = c.files["/run/rcvpn/rcwg0.conf"].decode()
    assert "PrivateKey" in conf and "fd00::2/128" in conf
    assert any("persistent-keepalive 25" in s for s in c.scripts)
    assert any("nameserver 10.66.0.1" in s for s in c.scripts)
    ks = " ".join(c.killswitch())
    assert f"ip route replace unreachable default metric {KILL_METRIC} table 51820" in ks
    assert f"ip route replace unreachable 10.66.0.0/24 metric {KILL_METRIC}" in ks
    assert "198.51.100.7/32 via 172.17.0.1" in ks


async def test_wireguard_without_ipv6_in_the_container_skips_ipv6_parts():
    c = FakeContainer(mode="wg", ipv6=False)
    t = _tunnel(c, _wg_spec())
    await t.connect()
    conf = c.files["/run/rcvpn/rcwg0.conf"].decode()
    assert "fd00::2" not in conf and "::/0" not in conf
    assert "Address = 10.66.0.2/32" in conf
    assert t.notes


async def test_wireguard_handshake_timeout_fails_and_tears_down():
    c = FakeContainer(mode="wg", handshake=False)
    t = _tunnel(c, _wg_spec(), timeout=4)
    with pytest.raises(VpnError) as exc:
        await t.connect()
    assert "did not complete a handshake with vpn.example:51820 within 4 seconds" in str(exc.value)
    assert any("wg-quick down" in s for s in c.scripts[-1:])


async def test_wireguard_interface_failure_reports_the_reason():
    c = FakeContainer(mode="wgfail")
    t = _tunnel(c, _wg_spec())
    with pytest.raises(VpnError, match="Protocol not supported|Operation not supported"):
        await t.connect()


async def test_wireguard_missing_client_names_the_image_update():
    c = FakeContainer(mode="wg", client=False)
    t = _tunnel(c, _wg_spec())
    with pytest.raises(VpnError, match="WireGuard client.*1.3.0"):
        await t.connect()


async def test_wireguard_stale_handshake_is_unhealthy():
    c = FakeContainer(mode="wg")
    t = _tunnel(c, _wg_spec())
    await t.connect()
    assert (await t.healthy())[0]
    c.now += 1000
    ok, reason = await t.healthy()
    assert not ok and "no WireGuard handshake" in reason


def test_routes_parser_skips_local_and_ipv6():
    routes = parse_routes("default dev wg0 table 51820\n10.0.0.0/8 dev wg0\nlocal 10.0.0.2 dev wg0 table local\n"
                          "fe80::/64 dev wg0\n10.0.0.0/8 dev wg0\n")
    assert routes == [{"dst": "0.0.0.0/0", "table": "51820"}, {"dst": "10.0.0.0/8", "table": "main"}]


def test_redaction_removes_credentials_keys_and_pem():
    text = (f"user operator pass {PASSWORD} key {WG_PRIV}\n-----BEGIN PRIVATE KEY-----\nabc\n"
            "-----END PRIVATE KEY-----")
    out = redact(text, ["operator", PASSWORD])
    assert PASSWORD not in out and "operator" not in out and WG_PRIV not in out and "abc" not in out


def test_last_useful_line_prefers_errors_over_noise():
    log = ("2026-12-19 10:00:00 OpenVPN 2.7.10\n"
           "2026-12-19 10:00:01 TLS Error: TLS key negotiation failed to occur within 60 seconds\n"
           "2026-12-19 10:00:01 NOTE: --mute triggered\n")
    assert last_useful_line(log, []) == "TLS Error: TLS key negotiation failed to occur within 60 seconds"


def test_ipv4_only_rewrite_keeps_ipv4_entries():
    out = wireguard_ipv4_only("Address = 10.0.0.2/32, fd00::2/128\nAllowedIPs = ::/0\nEndpoint = a:1\n")
    assert out == "Address = 10.0.0.2/32\nEndpoint = a:1\n"


def test_container_flags_only_change_for_vpn_sessions():
    assert vpn_run_args(None) == ["--network", "host"]
    assert vpn_run_args("openvpn") == ["--cap-add", "NET_ADMIN", "--device", "/dev/net/tun"]
    assert vpn_run_args("wireguard")[-2:] == ["--sysctl", "net.ipv4.conf.all.src_valid_mark=1"]


async def test_reconnect_restores_dns_before_the_tunnel_comes_up():
    c = FakeContainer()
    t = _tunnel(c, _ovpn_spec())
    await t.connect()
    c.scripts.clear()

    await t.reconnect()

    restore = next(i for i, s in enumerate(c.scripts) if "cat /run/rcvpn/resolv.conf.orig" in s)
    connect = next(i for i, s in enumerate(c.scripts) if "openvpn --config" in s)
    assert restore < connect


async def test_openvpn_applies_pushed_dns_and_search_domains_to_resolv_conf():
    pushed_log = (
        "2026-12-19 10:00:00 OpenVPN 2.7.10 x86_64-pc-linux-gnu\n"
        "2026-12-19 10:00:02 [corp] Peer Connection Initiated with [AF_INET]203.0.113.10:1194\n"
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,route 10.10.10.0 255.255.254.0,dhcp-option DNS 10.10.10.2,"
        "dhcp-option DNS 10.10.10.3,dhcp-option DOMAIN corp.internal,"
        "dhcp-option DOMAIN-SEARCH lab.internal,redirect-gateway def1,"
        "ifconfig 10.10.14.7 10.10.14.1,peer-id 0'\n"
        "2026-12-19 10:00:03 Initialization Sequence Completed\n"
    )
    c = FakeContainer(ovpn_log=pushed_log)
    t = _tunnel(c, _ovpn_spec())
    await t.connect()

    cmd = next(s for s in c.scripts if "openvpn --config" in s)
    assert "--verb 3" in cmd
    assert t.dns == ["10.10.10.2", "10.10.10.3", "corp.internal", "lab.internal"]
    dns_writes = [s for s in c.scripts if "> /etc/resolv.conf" in s]
    assert len(dns_writes) == 1
    assert "nameserver 10.10.10.2" in dns_writes[0]
    assert "nameserver 10.10.10.3" in dns_writes[0]
    assert "search corp.internal lab.internal" in dns_writes[0]
    assert "cp /etc/resolv.conf /run/rcvpn/resolv.conf.orig" in dns_writes[0]

    await t.disconnect()
    assert any("cat /run/rcvpn/resolv.conf.orig > /etc/resolv.conf" in s for s in c.scripts)


async def test_openvpn_reads_pushed_dns_from_full_log_when_tail_omits_push_reply():
    push_line = (
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,dhcp-option DNS 10.10.10.2,dhcp-option DOMAIN corp.internal'\n"
    )
    c = FakeContainer(ovpn_log=OVPN_LOG_OK, push_log=push_line)
    t = _tunnel(c, _ovpn_spec())
    await t.connect()

    assert t.dns == ["10.10.10.2", "corp.internal"]
    dns_writes = [s for s in c.scripts if "> /etc/resolv.conf" in s]
    assert len(dns_writes) == 1
    assert "nameserver 10.10.10.2" in dns_writes[0]
    assert "search corp.internal" in dns_writes[0]


async def test_openvpn_pushed_dns_skips_ipv6_when_disabled_and_never_wipes_resolv_conf():
    ipv6_only = (
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,dhcp-option DNS6 fd00::53'\n"
    )
    c1 = FakeContainer(ovpn_log=OVPN_LOG_OK, push_log=ipv6_only, ipv6=False)
    t1 = _tunnel(c1, _ovpn_spec())
    await t1.connect()

    assert t1.dns == []
    assert not any("> /etc/resolv.conf" in s for s in c1.scripts)
    assert any("IPv6 DNS servers were skipped" in n for n in t1.notes)

    mixed = (
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,dhcp-option DNS 10.10.10.2,dhcp-option DNS6 fd00::53'\n"
    )
    c2 = FakeContainer(ovpn_log=OVPN_LOG_OK, push_log=mixed, ipv6=False)
    t2 = _tunnel(c2, _ovpn_spec())
    await t2.connect()

    assert t2.dns == ["10.10.10.2"]
    dns_writes = [s for s in c2.scripts if "> /etc/resolv.conf" in s]
    assert len(dns_writes) == 1
    assert "nameserver 10.10.10.2" in dns_writes[0]
    assert "fd00::53" not in dns_writes[0]
    assert any("IPv6 DNS servers were skipped" in n for n in t2.notes)


async def test_openvpn_pushed_dns_preserves_nameservers_when_only_search_domain_pushed():
    domain_only = (
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,dhcp-option DOMAIN corp.internal'\n"
    )
    c = FakeContainer(ovpn_log=OVPN_LOG_OK, push_log=domain_only)
    t = _tunnel(c, _ovpn_spec())
    await t.connect()

    assert t.dns == ["corp.internal"]
    dns_writes = [s for s in c.scripts if "> /etc/resolv.conf" in s]
    assert len(dns_writes) == 1
    assert "grep -E '^[[:space:]]*nameserver[[:space:]]' /run/rcvpn/resolv.conf.orig" in dns_writes[0]
    assert "search corp.internal" in dns_writes[0]


async def test_openvpn_merges_pushed_dns_with_static_config_dns():
    push_line = (
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,dhcp-option DNS 10.10.10.2,dhcp-option DOMAIN corp.internal'\n"
    )
    spec = _ovpn_spec(
        summary={
            "needs_credentials": True,
            "remote_host": "edge.example",
            "dns": ["10.10.10.2", "10.10.10.5", "CORP.INTERNAL", "lab.internal"],
        }
    )
    c = FakeContainer(ovpn_log=OVPN_LOG_OK, push_log=push_line)
    t = _tunnel(c, spec)
    await t.connect()

    assert t.dns == ["10.10.10.2", "10.10.10.5", "corp.internal", "lab.internal"]
    dns_writes = [s for s in c.scripts if "> /etc/resolv.conf" in s]
    assert len(dns_writes) == 1
    assert "nameserver 10.10.10.2\nnameserver 10.10.10.5\nsearch corp.internal lab.internal" in dns_writes[0]


def test_parse_openvpn_pushed_dns_handles_continuations_retries_v26_and_rejects_injection():
    log = (
        "2026-12-19 10:00:01 PUSH: Received control message: "
        "'PUSH_REPLY,dhcp-option DNS 192.0.2.99'\n"
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,echo \"hello, world\",dhcp-option DNS 10.10.10.1,"
        "dns server 10 address 10.10.10.3,push-continuation 2'\n"
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,dns server 0 address 10.10.10.2:53,10.10.10.9:5353,"
        "dns search-domains corp.internal lab.internal,"
        "dhcp-option DOMAIN \"corp.internal';id #\",push-continuation 1'\n"
    )
    assert parse_openvpn_pushed_dns(log) == [
        "10.10.10.1",
        "10.10.10.2",
        "10.10.10.3",
        "corp.internal",
        "lab.internal",
    ]
