import asyncio
import base64
import secrets
import subprocess

import pytest
from redcell_core.engine import vpn as vpn_mod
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
                 ipv6=True, handshake=True, ovpn_log=None, push_log=None,
                 dns_write_exit=0, dns_write_out="", dns_restore_exit=0, dns_restore_out=""):
        self.client, self.tun, self.net_admin = client, tun, net_admin
        self.mode = mode
        self.polls_until_up = polls_until_up
        self.ipv6 = ipv6
        self.handshake = handshake
        self.ovpn_log = ovpn_log
        self.push_log = push_log
        self.dns_write_exit = dns_write_exit
        self.dns_write_out = dns_write_out
        self.dns_restore_exit = dns_restore_exit
        self.dns_restore_out = dns_restore_out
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
                if self.ovpn_log is not None:
                    out += f"@@LOG\n{self.ovpn_log}"
            else:
                out += f"HS {self.wg_hs}\nNOW {self.now}\n"
            return ExecResult(0, out)
        if "grep 'PUSH_REPLY'" in script:
            return ExecResult(0, self.push_log or "")
        if "cat /run/rcvpn/resolv.conf.orig > /etc/resolv.conf" in script:
            return ExecResult(self.dns_restore_exit, self.dns_restore_out)
        if "> /etc/resolv.conf" in script:
            return ExecResult(self.dns_write_exit, self.dns_write_out)
        if "pkill -x openvpn" in script or "wg-quick down" in script:
            self.alive = False
            self.iface = False
            return ExecResult(0, "")
        return ExecResult(0, "")

    def killswitch(self):
        return [s for s in self.scripts if "unreachable" in s or "via 172.17.0.1" in s]


def _ovpn_spec(**kw):
    return VpnSpec(profile_id="vpn-1", name="htb", kind="openvpn",
                   config=kw.get("config", "client\nremote edge.example 1337\n<ca>\nX\n</ca>\n"),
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


async def test_wireguard_stop_removes_policy_rules_after_conf_is_deleted():
    c = FakeContainer(mode="wg")
    t = _tunnel(c, _wg_spec())
    await t.connect()
    assert any(s.startswith("rm -f /run/rcvpn/client.ovpn /run/rcvpn/auth /run/rcvpn/rcwg0.conf") for s in c.scripts)
    await t.stop()
    stop_cmd = c.scripts[-1]
    assert "wg-quick down /run/rcvpn/rcwg0.conf" in stop_cmd
    assert "wg show rcwg0 fwmark" in stop_cmd
    assert "ip -4 rule del table '51820'" in stop_cmd
    assert "ip -4 route flush table '51820'" in stop_cmd
    assert "ip -4 rule del table main suppress_prefixlength 0" in stop_cmd
    assert "ip link del rcwg0" in stop_cmd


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
        "'PUSH_REPLY,echo 'a\"b',dhcp-option DNS 10.10.10.1,"
        "dns server 10 address 10.10.10.3,push-continuation 2'\n"
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,dns server 0 address 10.10.10.2:53,10.10.10.9:5353,"
        "dns search-domains corp.internal lab.internal,"
        "dhcp-option DOMAIN \"corp.internal';id #\",push-continuation 1'\n"
    )
    assert parse_openvpn_pushed_dns(log) == [
        "10.10.10.2",
        "10.10.10.3",
        "10.10.10.1",
        "corp.internal",
        "lab.internal",
    ]

    unmatched_quote_log = (
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,echo 'a\"b',dhcp-option DNS 10.1.0.53'\n"
    )
    assert parse_openvpn_pushed_dns(unmatched_quote_log) == ["10.1.0.53"]


async def test_openvpn_connect_fails_and_stops_daemon_when_resolv_conf_write_fails():
    push_line = (
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,dhcp-option DNS 10.10.10.2'\n"
    )
    c = FakeContainer(ovpn_log=OVPN_LOG_OK, push_log=push_line, dns_write_exit=1, dns_write_out="read-only fs")
    t = _tunnel(c, _ovpn_spec())
    with pytest.raises(VpnError, match="read-only fs"):
        await t.connect()
    assert t.status == "failed"
    assert t.dns == []
    assert any("cat /run/rcvpn/resolv.conf.orig > /etc/resolv.conf" in s for s in c.scripts)
    assert any("pkill -x openvpn" in s for s in c.scripts[-1:])


async def test_wireguard_connect_fails_and_tears_down_when_resolv_conf_write_fails():
    c = FakeContainer(mode="wg", dns_write_exit=1, dns_write_out="disk full")
    t = _tunnel(c, _wg_spec())
    with pytest.raises(VpnError, match="disk full"):
        await t.connect()
    assert t.status == "failed"
    assert t.dns == []
    assert any("wg-quick down" in s for s in c.scripts[-1:])


async def test_openvpn_honors_pull_filters_for_pushed_dns_while_keeping_static_dns():
    push_line = (
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,dhcp-option DNS 10.10.10.2,dhcp-option DNS 10.10.10.3,"
        "dns server 0 address 10.10.10.4,dhcp-option DOMAIN pushed.internal'\n"
    )
    cfg = (
        "client\n"
        "remote edge.example 1337\n"
        'pull-filter accept "dhcp-option DNS 10.10.10.3"\n'
        'pull-filter ignore "dhcp-option DNS"\n'
        'pull-filter ignore "dns"\n'
        "dhcp-option DNS 10.10.10.5\n"
        "<ca>\nX\n</ca>\n"
    )
    spec = _ovpn_spec(
        config=cfg,
        summary={"needs_credentials": True, "remote_host": "edge.example", "dns": ["10.10.10.5"]},
    )
    c = FakeContainer(ovpn_log=OVPN_LOG_OK, push_log=push_line)
    t = _tunnel(c, spec)
    await t.connect()

    assert t.dns == ["10.10.10.3", "10.10.10.5", "pushed.internal"]

    cont_log = (
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,dhcp-option DNS 10.10.10.2,push-continuation 2'\n"
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,dhcp-option DNS 10.10.10.9,push-continuation 1'\n"
    )
    assert parse_openvpn_pushed_dns(
        cont_log,
        pull_filters=[("accept", "dhcp-option DNS 10.10.10.9"), ("ignore", "")],
    ) == ["10.10.10.9"]


async def test_openvpn_applies_static_dns_for_legacy_profiles_without_summary_dns_key():
    cfg = (
        "client\n"
        "remote edge.example 1337\n"
        "dhcp-option DNS 10.10.10.5\n"
        "dhcp-option DOMAIN legacy.internal\n"
        "<ca>\nX\n</ca>\n"
    )
    spec = _ovpn_spec(
        config=cfg,
        summary={"needs_credentials": True, "remote_host": "edge.example"},
    )
    c = FakeContainer(ovpn_log=OVPN_LOG_OK)
    t = _tunnel(c, spec)
    await t.connect()

    assert t.dns == ["10.10.10.5", "legacy.internal"]
    dns_writes = [s for s in c.scripts if "> /etc/resolv.conf" in s]
    assert len(dns_writes) == 1
    assert "nameserver 10.10.10.5\nsearch legacy.internal" in dns_writes[0]


async def test_openvpn_declines_domain_scoped_and_non_plain_pushed_dns_servers():
    scoped_push = (
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,dns server 0 address 10.10.10.2,push-continuation 2'\n"
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,dns server 0 resolve-domains corp.internal,"
        "dns server 1 address 10.10.10.3,dns server 1 transport DoH,"
        "dns server 2 address 10.10.10.4,push-continuation 1'\n"
    )
    c = FakeContainer(ovpn_log=OVPN_LOG_OK, push_log=scoped_push)
    t = _tunnel(c, _ovpn_spec())
    await t.connect()
    assert t.dns == ["10.10.10.4"]
    assert any("domain-scoped" in n for n in t.notes)
    assert any("non-plain transport" in n for n in t.notes)

    # Same-ID replacement: pushed ID 0 completely replaces local ID 0 without inheriting scope.
    static_scope_cfg = (
        "client\nremote edge.example 1337\n"
        "dns server 0 resolve-domains corp.internal\n"
        "<ca>\nX\n</ca>\n"
    )
    c_static_scope = FakeContainer(
        ovpn_log=OVPN_LOG_OK,
        push_log=(
            "2026-12-19 10:00:02 PUSH: Received control message: "
            "'PUSH_REPLY,dns server 0 address 10.10.10.2,dns server 1 address 10.10.10.4'\n"
        ),
    )
    t_static_scope = _tunnel(c_static_scope, _ovpn_spec(config=static_scope_cfg))
    await t_static_scope.connect()
    assert t_static_scope.dns == ["10.10.10.2", "10.10.10.4"]
    assert not any("domain-scoped" in n for n in t_static_scope.notes)

    # Pushed resolve-domains replaces a static address stored at the same priority.
    static_addr_cfg = (
        "client\nremote edge.example 1337\n"
        "dns server 0 address 10.10.10.5\n"
        "<ca>\nX\n</ca>\n"
    )
    c_pushed_scope = FakeContainer(
        ovpn_log=OVPN_LOG_OK,
        push_log=(
            "2026-12-19 10:00:02 PUSH: Received control message: "
            "'PUSH_REPLY,dns server 0 resolve-domains corp.internal'\n"
        ),
    )
    t_pushed_scope = _tunnel(
        c_pushed_scope,
        _ovpn_spec(
            config=static_addr_cfg,
            summary={"needs_credentials": True, "remote_host": "edge.example", "dns": ["10.10.10.5"]},
        ),
    )
    await t_pushed_scope.connect()
    assert t_pushed_scope.dns == []

    # Ignoring the resolve-domains restriction via pull-filter lets the server install normally.
    ignore_scope_cfg = (
        "client\nremote edge.example 1337\n"
        'pull-filter ignore "dns server 0 resolve-domains"\n'
        "<ca>\nX\n</ca>\n"
    )
    c_ignore_scope = FakeContainer(ovpn_log=OVPN_LOG_OK, push_log=scoped_push)
    t_ignore_scope = _tunnel(c_ignore_scope, _ovpn_spec(config=ignore_scope_cfg))
    await t_ignore_scope.connect()
    assert t_ignore_scope.dns == ["10.10.10.2", "10.10.10.4"]


async def test_openvpn_pushed_dns_server_replaces_same_id_local_server():
    # Local ID 0 has scope only; pushed ID 0 provides an unscoped address and must survive.
    cfg_scope_only = (
        "client\nremote edge.example 1337\n"
        "dns server 0 resolve-domains private.internal\n"
        "<ca>\nX\n</ca>\n"
    )
    c1 = FakeContainer(
        ovpn_log=OVPN_LOG_OK,
        push_log=(
            "2026-12-19 10:00:02 PUSH: Received control message: "
            "'PUSH_REPLY,dns server 0 address 10.1.0.53'\n"
        ),
    )
    t1 = _tunnel(c1, _ovpn_spec(config=cfg_scope_only))
    await t1.connect()
    assert t1.dns == ["10.1.0.53"]
    assert not any("domain-scoped" in n for n in t1.notes)
    assert any("nameserver 10.1.0.53" in s for s in c1.scripts if "> /etc/resolv.conf" in s)

    # Local ID 0 has address + DoT; pushed ID 0 replaces both without inheriting DoT.
    cfg_dot = (
        "client\nremote edge.example 1337\n"
        "dns server 0 address 10.10.10.5\n"
        "dns server 0 transport DoT\n"
        "<ca>\nX\n</ca>\n"
    )
    c2 = FakeContainer(
        ovpn_log=OVPN_LOG_OK,
        push_log=(
            "2026-12-19 10:00:02 PUSH: Received control message: "
            "'PUSH_REPLY,dns server 0 address 10.1.0.53'\n"
        ),
    )
    t2 = _tunnel(c2, _ovpn_spec(config=cfg_dot))
    await t2.connect()
    assert t2.dns == ["10.1.0.53"]
    assert not any("non-plain transport" in n for n in t2.notes)

    # Local ID 0 has address; pushed ID 0 replaces it with a domain-scoped record (excluded).
    cfg_plain = (
        "client\nremote edge.example 1337\n"
        "dns server 0 address 10.10.10.5\n"
        "<ca>\nX\n</ca>\n"
    )
    c3 = FakeContainer(
        ovpn_log=OVPN_LOG_OK,
        push_log=(
            "2026-12-19 10:00:02 PUSH: Received control message: "
            "'PUSH_REPLY,dns server 0 address 10.1.0.53,dns server 0 resolve-domains corp.internal'\n"
        ),
    )
    t3 = _tunnel(c3, _ovpn_spec(config=cfg_plain))
    await t3.connect()
    assert t3.dns == []
    assert any("domain-scoped" in n for n in t3.notes)

    # Distinct IDs merge sorted by ascending priority; scoped local ID 0 does not affect pushed ID 1.
    cfg_neg = (
        "client\nremote edge.example 1337\n"
        "dns server -1 address 10.10.10.5\n"
        "<ca>\nX\n</ca>\n"
    )
    c4 = FakeContainer(
        ovpn_log=OVPN_LOG_OK,
        push_log=(
            "2026-12-19 10:00:02 PUSH: Received control message: "
            "'PUSH_REPLY,dns server -1 address 192.0.2.99,dns server 0 address 10.1.0.53'\n"
        ),
    )
    t4 = _tunnel(c4, _ovpn_spec(config=cfg_neg))
    await t4.connect()
    assert t4.dns == ["10.10.10.5", "10.1.0.53"]

    cfg_distinct_scoped = (
        "client\nremote edge.example 1337\n"
        "dns server 0 address 10.10.10.5\n"
        "dns server 0 resolve-domains corp.internal\n"
        "<ca>\nX\n</ca>\n"
    )
    c5 = FakeContainer(
        ovpn_log=OVPN_LOG_OK,
        push_log=(
            "2026-12-19 10:00:02 PUSH: Received control message: "
            "'PUSH_REPLY,dns server 1 address 10.1.0.53'\n"
        ),
    )
    t5 = _tunnel(c5, _ovpn_spec(config=cfg_distinct_scoped))
    await t5.connect()
    assert t5.dns == ["10.1.0.53"]
    assert any("domain-scoped" in n for n in t5.notes)

    # pull-filter ignore prevents pushed ID 0 from replacing local ID 0.
    cfg_filtered = (
        "client\nremote edge.example 1337\n"
        'pull-filter ignore "dns server 0"\n'
        "dns server 0 address 10.10.10.5\n"
        "<ca>\nX\n</ca>\n"
    )
    c6 = FakeContainer(
        ovpn_log=OVPN_LOG_OK,
        push_log=(
            "2026-12-19 10:00:02 PUSH: Received control message: "
            "'PUSH_REPLY,dns server 0 address 10.1.0.53'\n"
        ),
    )
    t6 = _tunnel(c6, _ovpn_spec(config=cfg_filtered))
    await t6.connect()
    assert t6.dns == ["10.10.10.5"]


async def test_openvpn_final_transport_plain_clears_earlier_exclusion_in_legacy_and_pushed():
    legacy_cfg = (
        "client\nremote edge.example 1337\n"
        "dns server 0 address 10.10.10.5\n"
        "dns server 0 transport DoT\n"
        "dns server 0 transport plain\n"
        "<ca>\nX\n</ca>\n"
    )
    c1 = FakeContainer(ovpn_log=OVPN_LOG_OK)
    t1 = _tunnel(c1, _ovpn_spec(config=legacy_cfg, summary={"needs_credentials": True, "remote_host": "edge.example"}))
    await t1.connect()
    assert t1.dns == ["10.10.10.5"]
    assert not any("non-plain transport" in n for n in t1.notes)

    pushed_back_to_plain = (
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,dns server 0 address 10.1.0.53,dns server 0 transport DoT,push-continuation 2'\n"
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,dns server 0 transport plain,push-continuation 1'\n"
    )
    c2 = FakeContainer(ovpn_log=OVPN_LOG_OK, push_log=pushed_back_to_plain)
    t2 = _tunnel(c2, _ovpn_spec())
    await t2.connect()
    assert t2.dns == ["10.1.0.53"]
    assert not any("non-plain transport" in n for n in t2.notes)

    pushed_to_doh = (
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,dns server 0 address 10.1.0.53,dns server 0 transport plain,"
        "dns server 0 transport DoH'\n"
    )
    c3 = FakeContainer(ovpn_log=OVPN_LOG_OK, push_log=pushed_to_doh)
    t3 = _tunnel(c3, _ovpn_spec())
    await t3.connect()
    assert t3.dns == []
    assert any("non-plain transport" in n for n in t3.notes)


async def test_reconnect_aborts_before_connect_when_dns_restore_fails():
    c = FakeContainer()
    t = _tunnel(c, _ovpn_spec())
    await t.connect()
    c.scripts.clear()
    c.dns_restore_exit = 1
    c.dns_restore_out = "read-only filesystem"

    with pytest.raises(VpnError, match="read-only filesystem"):
        await t.reconnect()
    assert t.status == "failed"
    assert not any("openvpn --config" in s for s in c.scripts)


async def test_disconnect_retains_backup_wipes_secrets_and_fails_when_dns_restore_fails():
    c = FakeContainer()
    t = _tunnel(c, _ovpn_spec())
    await t.connect()
    c.scripts.clear()
    c.dns_restore_exit = 1
    c.dns_restore_out = "permission denied"

    with pytest.raises(VpnError, match="permission denied"):
        await t.disconnect()
    assert t.status == "failed"
    restore_cmd = next(s for s in c.scripts if "cat /run/rcvpn/resolv.conf.orig > /etc/resolv.conf" in s)
    assert restore_cmd.index("rm -f /run/rcvpn/client.ovpn /run/rcvpn/auth") < restore_cmd.index(
        "cat /run/rcvpn/resolv.conf.orig > /etc/resolv.conf"
    )
    assert "|| exit 1" in restore_cmd


class _ShellContainer:
    async def run(self, script, on_output=None):
        proc = subprocess.run(["sh", "-c", script], capture_output=True, text=True, check=False)
        return ExecResult(proc.returncode, proc.stdout + proc.stderr)


async def test_resolv_conf_backup_write_and_restore_shell_semantics(tmp_path, monkeypatch):
    vpn_dir = tmp_path / "rcvpn"
    resolv = tmp_path / "resolv.conf"
    orig_text = "nameserver 127.0.0.11\noptions ndots:0\n"
    resolv.write_text(orig_text)

    monkeypatch.setattr(vpn_mod, "VPN_DIR", str(vpn_dir))
    monkeypatch.setattr(vpn_mod, "RESOLV_CONF", str(resolv))
    backend = _ShellContainer()

    # Backup failure (missing parent dir) aborts both server and search-only updates cleanly.
    t_fail = _tunnel(backend, _ovpn_spec())
    with pytest.raises(VpnError, match="Could not update"):
        await t_fail._apply_dns(["10.10.10.2"])
    assert t_fail.dns == []
    assert resolv.read_text() == orig_text
    assert not (vpn_dir / "resolv.conf.orig").exists()
    assert not (vpn_dir / "resolv.conf.orig.tmp").exists()

    t_search_fail = _tunnel(backend, _ovpn_spec())
    with pytest.raises(VpnError, match="Could not update"):
        await t_search_fail._apply_dns(["corp.internal"])
    assert t_search_fail.dns == []
    assert resolv.read_text() == orig_text
    assert not (vpn_dir / "resolv.conf.orig").exists()

    # Valid directory: atomic backup + server write + search-only write + restore cleanup.
    vpn_dir.mkdir()
    t_ok = _tunnel(backend, _ovpn_spec())
    await t_ok._apply_dns(["10.10.10.2", "corp.internal"])
    assert t_ok.dns == ["10.10.10.2", "corp.internal"]
    assert (vpn_dir / "resolv.conf.orig").read_text() == orig_text
    assert resolv.read_text() == "nameserver 10.10.10.2\nsearch corp.internal\n"

    await t_ok._apply_dns(["lab.internal"])
    assert t_ok.dns == ["lab.internal"]
    assert resolv.read_text() == "nameserver 127.0.0.11\nsearch lab.internal\n"

    await t_ok._restore_dns(cleanup=True)
    assert resolv.read_text() == orig_text
    assert not vpn_dir.exists()

    # Restore failure retains resolv.conf.orig while wiping secret files.
    vpn_dir.mkdir()
    (vpn_dir / "client.ovpn").write_text("client\n")
    (vpn_dir / "auth").write_text("op\nsecret\n")
    (vpn_dir / "resolv.conf.orig").write_text(orig_text)
    resolv.unlink()
    resolv.mkdir()
    t_restore_fail = _tunnel(backend, _ovpn_spec())
    with pytest.raises(VpnError, match="Could not restore"):
        await t_restore_fail._restore_dns(cleanup=True)
    assert t_restore_fail.status == "failed"
    assert not (vpn_dir / "client.ovpn").exists()
    assert not (vpn_dir / "auth").exists()
    assert (vpn_dir / "resolv.conf.orig").read_text() == orig_text


class _CorruptingWriteShellContainer(_ShellContainer):
    def __init__(self, resolv_path, partial_text):
        self._resolv_path = resolv_path
        self._partial_text = partial_text
        self.corrupt_next = False

    async def run(self, script, on_output=None):
        if self.corrupt_next and "printf" in script:
            self.corrupt_next = False
            self._resolv_path.write_text(self._partial_text)
            return ExecResult(1, "no space left on device")
        return await super().run(script, on_output=on_output)


class _QueuedRestoreContainer(FakeContainer):
    def __init__(self, restore_exits, **kw):
        super().__init__(**kw)
        self._restore_exits = list(restore_exits)

    async def run(self, script, on_output=None):
        if "cat /run/rcvpn/resolv.conf.orig > /etc/resolv.conf" in script:
            self.scripts.append(script)
            rc = self._restore_exits.pop(0) if self._restore_exits else self.dns_restore_exit
            return ExecResult(rc, self.dns_restore_out)
        return await super().run(script, on_output=on_output)


class _MissingAddrOnFactsContainer(FakeContainer):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.drop_addr = False

    async def run(self, script, on_output=None):
        if self.drop_addr and "@@ROUTES" in script:
            self.scripts.append(script)
            return ExecResult(0, "@@ROUTES\n")
        return await super().run(script, on_output=on_output)


async def test_failed_reconnect_rolls_back_partial_and_post_apply_resolv_conf_writes(tmp_path, monkeypatch):
    # Real shell test: partial write failure rolls back resolv.conf while retaining backup.
    vpn_dir = tmp_path / "rcvpn"
    resolv = tmp_path / "resolv.conf"
    orig_text = "nameserver 127.0.0.11\noptions ndots:0\n"
    resolv.write_text(orig_text)
    vpn_dir.mkdir()
    monkeypatch.setattr(vpn_mod, "VPN_DIR", str(vpn_dir))
    monkeypatch.setattr(vpn_mod, "RESOLV_CONF", str(resolv))

    sh_backend = _CorruptingWriteShellContainer(resolv, "nameserver 10.10.")
    t_sh = _tunnel(sh_backend, _ovpn_spec())
    await t_sh._apply_dns(["10.10.10.2"])
    sh_backend.corrupt_next = True
    with pytest.raises(VpnError, match="no space left on device"):
        await t_sh._apply_dns(["10.10.10.9"])
    assert t_sh.status == "failed"
    assert t_sh.dns == []
    assert resolv.read_text() == orig_text
    assert (vpn_dir / "resolv.conf.orig").read_text() == orig_text

    # Case A: reconnect write failure rolls back resolv.conf and stops OpenVPN.
    monkeypatch.setattr(vpn_mod, "VPN_DIR", "/run/rcvpn")
    monkeypatch.setattr(vpn_mod, "RESOLV_CONF", "/etc/resolv.conf")
    push_line = (
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,dhcp-option DNS 10.10.10.2'\n"
    )
    c_a = FakeContainer(ovpn_log=OVPN_LOG_OK, push_log=push_line)
    t_a = _tunnel(c_a, _ovpn_spec())
    await t_a.connect()
    c_a.scripts.clear()
    c_a.dns_write_exit = 1
    c_a.dns_write_out = "write failed"
    with pytest.raises(VpnError, match="write failed"):
        await t_a.reconnect()
    assert t_a.status == "failed"
    assert t_a.dns == []
    write_idx = next(i for i, s in enumerate(c_a.scripts) if "> /etc/resolv.conf" in s and "cat " not in s)
    rollback_idx = next(
        i for i, s in enumerate(c_a.scripts)
        if i > write_idx and "cat /run/rcvpn/resolv.conf.orig > /etc/resolv.conf" in s
    )
    stop_idx = next(i for i, s in enumerate(c_a.scripts) if i > rollback_idx and "pkill -x openvpn" in s)
    assert write_idx < rollback_idx < stop_idx

    # Case B: persistent rollback failure is reported once, backup is retained, OpenVPN is stopped.
    c_b = _QueuedRestoreContainer(
        [0, 1],
        ovpn_log=OVPN_LOG_OK,
        push_log=push_line,
        dns_restore_exit=1,
        dns_restore_out="disk offline",
    )
    t_b = _tunnel(c_b, _ovpn_spec())
    await t_b.connect()
    c_b.scripts.clear()
    c_b.dns_write_exit = 1
    c_b.dns_write_out = "truncated write"
    with pytest.raises(VpnError) as exc_b:
        await t_b.reconnect()
    msg_b = str(exc_b.value)
    assert "rollback restore also failed" in msg_b and "disk offline" in msg_b
    assert msg_b.count("rollback restore also failed") == 1
    assert t_b.status == "failed"
    assert t_b.dns == []
    assert t_b._dns_needs_rollback is True
    assert not any("rm -rf /run/rcvpn" in s for s in c_b.scripts)
    assert any("pkill -x openvpn" in s for s in c_b.scripts[-1:])

    # Case D: transient rollback failure succeeds when connect() retries restoration.
    c_d = _QueuedRestoreContainer(
        [0, 1, 0],
        ovpn_log=OVPN_LOG_OK,
        push_log=push_line,
        dns_restore_out="temporary failure",
    )
    t_d = _tunnel(c_d, _ovpn_spec())
    await t_d.connect()
    c_d.scripts.clear()
    c_d.dns_write_exit = 1
    c_d.dns_write_out = "truncated write"
    with pytest.raises(VpnError) as exc_d:
        await t_d.reconnect()
    assert "truncated write" in str(exc_d.value)
    assert "rollback restore also failed" not in str(exc_d.value)
    assert t_d.status == "failed"
    assert t_d.dns == []
    assert t_d._dns_needs_rollback is False
    write_idx_d = next(i for i, s in enumerate(c_d.scripts) if "> /etc/resolv.conf" in s and "cat " not in s)
    rb_attempts = [
        i for i, s in enumerate(c_d.scripts)
        if i > write_idx_d and "cat /run/rcvpn/resolv.conf.orig > /etc/resolv.conf" in s
    ]
    assert len(rb_attempts) == 2
    assert any("pkill -x openvpn" in s for s in c_d.scripts[-1:])

    # Case C: post-apply failure in _read_facts rolls back resolv.conf and stops OpenVPN.
    c_c = _MissingAddrOnFactsContainer(ovpn_log=OVPN_LOG_OK, push_log=push_line)
    t_c = _tunnel(c_c, _ovpn_spec())
    await t_c.connect()
    c_c.scripts.clear()
    c_c.drop_addr = True
    with pytest.raises(VpnError, match="no IPv4 address"):
        await t_c.reconnect()
    assert t_c.status == "failed"
    assert t_c.dns == []
    write_idx_c = next(i for i, s in enumerate(c_c.scripts) if "> /etc/resolv.conf" in s and "cat " not in s)
    rollback_idx_c = next(
        i for i, s in enumerate(c_c.scripts)
        if i > write_idx_c and "cat /run/rcvpn/resolv.conf.orig > /etc/resolv.conf" in s
    )
    stop_idx_c = next(i for i, s in enumerate(c_c.scripts) if i > rollback_idx_c and "pkill -x openvpn" in s)
    assert write_idx_c < rollback_idx_c < stop_idx_c


class _CancelOnDnsContainer(FakeContainer):
    def __init__(self, *, restore_exc=None, **kw):
        super().__init__(**kw)
        self.restore_exc = restore_exc
        self.cancelled_once = False

    async def run(self, script, on_output=None):
        if "cat /run/rcvpn/resolv.conf.orig > /etc/resolv.conf" in script:
            self.scripts.append(script)
            if self.restore_exc is not None:
                raise self.restore_exc
            return ExecResult(self.dns_restore_exit, self.dns_restore_out)
        if "> /etc/resolv.conf" in script and not self.cancelled_once:
            self.cancelled_once = True
            self.scripts.append(script)
            raise asyncio.CancelledError()
        return await super().run(script, on_output=on_output)


class _CancelOnWriteShellContainer(_ShellContainer):
    def __init__(self, resolv_path, modified_text):
        self._resolv_path = resolv_path
        self._modified_text = modified_text
        self.cancel_next = False

    async def run(self, script, on_output=None):
        if self.cancel_next and "printf" in script:
            self.cancel_next = False
            self._resolv_path.write_text(self._modified_text)
            raise asyncio.CancelledError()
        return await super().run(script, on_output=on_output)


async def test_openvpn_cancellation_during_dns_apply_restores_dns_and_stops_client(tmp_path, monkeypatch):
    push_line = (
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,dhcp-option DNS 10.10.10.2'\n"
    )
    # Test A: cancellation mid-_apply_dns rolls back DNS (even with self.dns empty) and stops OpenVPN.
    c_a = _CancelOnDnsContainer(ovpn_log=OVPN_LOG_OK, push_log=push_line)
    t_a = _tunnel(c_a, _ovpn_spec())
    with pytest.raises(asyncio.CancelledError):
        await t_a.connect()
    assert t_a.dns == []
    write_idx = next(i for i, s in enumerate(c_a.scripts) if "> /etc/resolv.conf" in s and "cat " not in s)
    rollback_idx = next(
        i for i, s in enumerate(c_a.scripts)
        if i > write_idx and "cat /run/rcvpn/resolv.conf.orig > /etc/resolv.conf" in s
    )
    stop_idx = next(i for i, s in enumerate(c_a.scripts) if i > rollback_idx and "pkill -x openvpn" in s)
    assert write_idx < rollback_idx < stop_idx

    # Test B: rollback exception does not mask CancelledError, records error, and still stops OpenVPN.
    c_b = _CancelOnDnsContainer(
        restore_exc=RuntimeError("restore transport lost"),
        ovpn_log=OVPN_LOG_OK,
        push_log=push_line,
    )
    t_b = _tunnel(c_b, _ovpn_spec())
    with pytest.raises(asyncio.CancelledError):
        await t_b.connect()
    assert t_b.error and "restore transport lost" in t_b.error
    assert any("pkill -x openvpn" in s for s in c_b.scripts[-1:])

    c_b2 = _CancelOnDnsContainer(
        dns_restore_exit=1,
        dns_restore_out="restore failed",
        ovpn_log=OVPN_LOG_OK,
        push_log=push_line,
    )
    t_b2 = _tunnel(c_b2, _ovpn_spec())
    with pytest.raises(asyncio.CancelledError):
        await t_b2.connect()
    assert t_b2.error and "restore failed" in t_b2.error
    assert any("pkill -x openvpn" in s for s in c_b2.scripts[-1:])

    # Test C: WireGuard cancellation during _apply_dns rolls back DNS and tears down interface.
    c_c = _CancelOnDnsContainer(mode="wg")
    t_c = _tunnel(c_c, _wg_spec())
    with pytest.raises(asyncio.CancelledError):
        await t_c.connect()
    assert t_c.dns == []
    wg_write_idx = next(i for i, s in enumerate(c_c.scripts) if "> /etc/resolv.conf" in s and "cat " not in s)
    wg_rb_idx = next(
        i for i, s in enumerate(c_c.scripts)
        if i > wg_write_idx and "cat /run/rcvpn/resolv.conf.orig > /etc/resolv.conf" in s
    )
    wg_stop_idx = next(i for i, s in enumerate(c_c.scripts) if i > wg_rb_idx and "wg-quick down" in s)
    assert wg_write_idx < wg_rb_idx < wg_stop_idx

    # Test D: real shell rollback restores resolv.conf modified before cancellation while retaining backup.
    vpn_dir = tmp_path / "rcvpn"
    resolv = tmp_path / "resolv.conf"
    orig_text = "nameserver 127.0.0.11\noptions ndots:0\n"
    resolv.write_text(orig_text)
    vpn_dir.mkdir()
    (vpn_dir / "resolv.conf.orig").write_text(orig_text)
    monkeypatch.setattr(vpn_mod, "VPN_DIR", str(vpn_dir))
    monkeypatch.setattr(vpn_mod, "RESOLV_CONF", str(resolv))

    sh_backend = _CancelOnWriteShellContainer(resolv, "nameserver 10.10.10.2\n")
    t_d = _tunnel(sh_backend, _ovpn_spec())
    sh_backend.cancel_next = True
    with pytest.raises(asyncio.CancelledError):
        await t_d._apply_dns(["10.10.10.2"])
    assert t_d.dns == []
    assert resolv.read_text() == orig_text
    assert (vpn_dir / "resolv.conf.orig").read_text() == orig_text


async def test_openvpn_route_nopull_suppresses_pushed_dns_but_preserves_static_dns():
    push_line = (
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,dhcp-option DNS 10.1.0.53,dhcp-option DOMAIN pushed.internal,"
        "dns server 0 address 10.1.0.54,dns search-domains pushed2.internal'\n"
    )
    for directive in ("route-nopull", "--route-nopull"):
        cfg = f"client\nremote edge.example 1337\n{directive}\n<ca>\nX\n</ca>\n"
        c = FakeContainer(ovpn_log=OVPN_LOG_OK, push_log=push_line)
        t = _tunnel(c, _ovpn_spec(config=cfg))
        await t.connect()
        assert t.status == "connected"
        assert t.dns == []
        assert not any("> /etc/resolv.conf" in s for s in c.scripts)

    static_cfg = (
        "client\nremote edge.example 1337\n"
        "route-nopull\n"
        "dhcp-option DNS 10.10.10.5\n"
        "dns server 0 address 10.10.10.6\n"
        "dhcp-option DOMAIN corp.internal\n"
        "<ca>\nX\n</ca>\n"
    )
    c_static = FakeContainer(ovpn_log=OVPN_LOG_OK, push_log=push_line)
    t_static = _tunnel(c_static, _ovpn_spec(config=static_cfg))
    await t_static.connect()
    assert t_static.dns == ["10.10.10.6", "10.10.10.5", "corp.internal"]

    commented_cfg = (
        "client\nremote edge.example 1337\n"
        "# route-nopull\n"
        "<ca>\nX\n</ca>\n"
    )
    c_commented = FakeContainer(ovpn_log=OVPN_LOG_OK, push_log=push_line)
    t_commented = _tunnel(c_commented, _ovpn_spec(config=commented_cfg))
    await t_commented.connect()
    assert t_commented.dns == ["10.1.0.54", "10.1.0.53", "pushed.internal", "pushed2.internal"]


class _InterruptedRollbackShellContainer(_ShellContainer):
    def __init__(self, resolv_path, partial_text):
        self._resolv_path = resolv_path
        self._partial_text = partial_text
        self.phase = "idle"
        self.scripts: list[str] = []
        self.rollback_attempts = 0
        self._fake = FakeContainer(ovpn_log=OVPN_LOG_OK, push_log=(
            "2026-12-19 10:00:02 PUSH: Received control message: "
            "'PUSH_REPLY,dhcp-option DNS 10.10.10.9'\n"
        ))

    async def write_secret(self, path, data):
        await self._fake.write_secret(path, data)

    async def run(self, script, on_output=None):
        self.scripts.append(script)
        if "PREFLIGHT_DONE" in script or "openvpn --config" in script or "echo @@PID" in script \
                or "grep 'PUSH_REPLY'" in script or "pkill -x openvpn" in script:
            return await self._fake.run(script, on_output=on_output)
        if self.phase == "corrupt_write" and "printf" in script:
            self.phase = "cancel_first_rollback"
            self._resolv_path.write_text(self._partial_text)
            return ExecResult(1, "no space left on device")
        if "cat " in script and "resolv.conf.orig" in script:
            self.rollback_attempts += 1
            if self.phase == "cancel_first_rollback":
                self.phase = "allow_retry_rollback"
                raise asyncio.CancelledError()
        return await super().run(script, on_output=on_output)


async def test_interrupted_rollback_is_retried_by_connect_and_restores_resolv_conf(tmp_path, monkeypatch):
    vpn_dir = tmp_path / "rcvpn"
    resolv = tmp_path / "resolv.conf"
    orig_text = "nameserver 127.0.0.11\noptions ndots:0\n"
    resolv.write_text(orig_text)
    vpn_dir.mkdir()
    (vpn_dir / "resolv.conf.orig").write_text(orig_text)
    monkeypatch.setattr(vpn_mod, "VPN_DIR", str(vpn_dir))
    monkeypatch.setattr(vpn_mod, "RESOLV_CONF", str(resolv))

    backend = _InterruptedRollbackShellContainer(resolv, "nameserver 10.0.")
    backend.phase = "corrupt_write"
    t = _tunnel(backend, _ovpn_spec())
    with pytest.raises(asyncio.CancelledError):
        await t.connect()
    assert backend.rollback_attempts == 2
    assert t._dns_needs_rollback is False
    assert t.dns == []
    assert resolv.read_text() == orig_text
    assert (vpn_dir / "resolv.conf.orig").read_text() == orig_text
    assert any("pkill -x openvpn" in s for s in backend.scripts[-1:])


async def test_openvpn_static_trailing_comments_and_dnssec_yes_runtime():
    legacy_cfg = (
        "client\nremote edge.example 1337\n"
        "dhcp-option DNS 10.1.0.53 # previous DNS 8.8.8.8\n"
        "route-nopull # ignore pushed routes and DNS\n"
        "<ca>\nX\n</ca>\n"
    )
    c_legacy = FakeContainer(
        ovpn_log=OVPN_LOG_OK,
        push_log=(
            "2026-12-19 10:00:02 PUSH: Received control message: "
            "'PUSH_REPLY,dhcp-option DNS 8.8.4.4'\n"
        ),
    )
    t_legacy = _tunnel(c_legacy, _ovpn_spec(config=legacy_cfg))
    await t_legacy.connect()
    assert t_legacy.dns == ["10.1.0.53"]

    dnssec_push = (
        "2026-12-19 10:00:02 PUSH: Received control message: "
        "'PUSH_REPLY,dns server 0 address 10.1.0.53,dns server 0 dnssec yes,"
        "dns server 1 address 10.1.0.54,dns server 1 dnssec optional,"
        "dns server 2 address 10.1.0.55,dns server 2 dnssec yes,dns server 2 dnssec no'\n"
    )
    c_dnssec = FakeContainer(ovpn_log=OVPN_LOG_OK, push_log=dnssec_push)
    t_dnssec = _tunnel(c_dnssec, _ovpn_spec())
    await t_dnssec.connect()
    assert t_dnssec.dns == ["10.1.0.54", "10.1.0.55"]
    assert any("requiring DNSSEC" in n for n in t_dnssec.notes)

    static_dnssec_cfg = (
        "client\nremote edge.example 1337\n"
        "dns server 0 address 10.10.10.5\n"
        "dns server 0 dnssec yes\n"
        "<ca>\nX\n</ca>\n"
    )
    c_replace = FakeContainer(
        ovpn_log=OVPN_LOG_OK,
        push_log=(
            "2026-12-19 10:00:02 PUSH: Received control message: "
            "'PUSH_REPLY,dns server 0 address 10.1.0.53'\n"
        ),
    )
    t_replace = _tunnel(c_replace, _ovpn_spec(config=static_dnssec_cfg))
    await t_replace.connect()
    assert t_replace.dns == ["10.1.0.53"]
    assert not any("requiring DNSSEC" in n for n in t_replace.notes)


async def test_openvpn_persist_tun_reconnect_log_is_reported_unhealthy():
    c = FakeContainer(ovpn_log=OVPN_LOG_OK)
    t = _tunnel(c, _ovpn_spec())
    await t.connect()
    assert await t.healthy() == (True, "")

    c.ovpn_log = (
        OVPN_LOG_OK
        + "2026-12-19 10:05:00 [htb] Inactivity timeout (--ping-restart), restarting\n"
        + "2026-12-19 10:05:00 SIGUSR1[soft,ping-restart] received, process restarting\n"
    )
    ok, reason = await t.healthy()
    assert not ok and "reconnecting" in reason

    c.ovpn_log = c.ovpn_log + "2026-12-19 10:05:10 Initialization Sequence Completed\n"
    assert await t.healthy() == (True, "")

    c.ovpn_log = "2026-12-19 10:10:00 Restart pause, 5 second(s)\n" * 40
    ok, reason = await t.healthy()
    assert not ok and "reconnecting" in reason

    c.ovpn_log = (
        "2026-12-19 10:00:01 Connection reset, restarting\n"
        + OVPN_LOG_OK
    )
    assert await t.healthy() == (True, "")
