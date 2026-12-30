from __future__ import annotations

import asyncio
import ipaddress
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from ..vpn import (
    OPENVPN,
    WIREGUARD,
    OpenVpnDnsConfig,
    _ovpn_tokenize,
    apply_openvpn_dns_tokens,
    is_dns_domain,
    parse_openvpn_config_dns,
    pull_filter_allows,
    resolve_openvpn_dns,
)

VPN_DIR = "/run/rcvpn"
RESOLV_CONF = "/etc/resolv.conf"
INTERFACES = {OPENVPN: "rcvpn0", WIREGUARD: "rcwg0"}
CLIENT_LABEL = {OPENVPN: "OpenVPN", WIREGUARD: "WireGuard"}
KILL_METRIC = 4095
PIN_METRIC = 4094
STALE_HANDSHAKE_SEC = 330
DEFAULT_KEEPALIVE = 25
IMAGE_HINT = "Update the Kali execution image (ghcr.io/martian56/redcell-kali) to 1.3.0 or later."

_TS_PREFIX = re.compile(r"^(?:\w{3} \w{3}\s+\d+ [\d:]+ \d{4}|\d{4}-\d{2}-\d{2} [\d:]+)\s+")
_PEM = re.compile(r"-----BEGIN [^-]+-----.*?-----END [^-]+-----", re.S)
_LONG_B64 = re.compile(r"[A-Za-z0-9+/]{32,}={0,2}")
_ERROR_HINTS = ("error", "fail", "fatal", "cannot", "can't", "refused", "unreachable", "timed out",
                "timeout", "exiting", "resolve", "denied", "invalid", "unknown", "unrecognized",
                "not found", "no such", "missing", "unable")
_NOISE = ("note: --", "deprecated", "warning: file", "warning: --", "--cipher is not set",
          "ovpn-dco", "data channel offload", "wg-quick(8)")
_ENDPOINT_LOG = re.compile(r"(?:Peer Connection Initiated with|link remote:)\s*\[AF_INET6?\]([0-9A-Fa-f.:]+?):(\d+)")
_OVPN_RECONNECT_RE = re.compile(
    r"(?:Inactivity timeout|SIGUSR1\[soft,|Restart pause|Connection reset|Re-establishing connection|AUTH_FAILED)"
)


def openvpn_log_reconnecting(log: str) -> bool:
    """True when recent OpenVPN log lines show a drop or reconnect after the last completed handshake."""
    if not log:
        return False
    marker = "Initialization Sequence Completed"
    idx = log.rfind(marker)
    tail = log[idx + len(marker):] if idx >= 0 else log
    return bool(_OVPN_RECONNECT_RE.search(tail))

_PUSH_REPLY_LOG = re.compile(r"PUSH:\s+Received control message:\s+'(PUSH_REPLY(?:,.*)?)'\s*$", re.M)


class VpnError(RuntimeError):
    pass


@dataclass
class VpnSpec:
    profile_id: str
    name: str
    kind: str
    config: str
    username: str | None = None
    password: str | None = None
    summary: dict = field(default_factory=dict)

    @property
    def interface(self) -> str:
        return INTERFACES[self.kind]

    @property
    def label(self) -> str:
        return CLIENT_LABEL[self.kind]

    @property
    def uses_credentials(self) -> bool:
        has = bool(self.username and self.password)
        return has and bool(self.summary.get("needs_credentials", has))

    def secrets(self) -> list[str]:
        out = [x for x in (self.username, self.password) if x and len(x) >= 3]
        for line in self.config.splitlines():
            key, _, value = line.partition("=")
            if key.strip().lower() in ("privatekey", "presharedkey") and value.strip():
                out.append(value.strip())
        return out


def redact(text: str, secrets: list[str]) -> str:
    out = _PEM.sub("[redacted]", text or "")
    for secret in sorted({s for s in secrets if s}, key=len, reverse=True):
        out = out.replace(secret, "[redacted]")
    return _LONG_B64.sub("[redacted]", out)


def last_useful_line(log: str, secrets: list[str]) -> str:
    lines = []
    for raw in (log or "").splitlines():
        line = _TS_PREFIX.sub("", raw.strip()).strip()
        if not line or line.startswith(("EXIT=", "@@", "ADDR ", "HS ", "NOW ", "ALIVE")):
            continue
        if line.startswith("[#]"):
            continue
        lines.append(line)
    useful = [ln for ln in lines if not any(n in ln.lower() for n in _NOISE)]
    pick = next((ln for ln in reversed(useful) if any(h in ln.lower() for h in _ERROR_HINTS)), None)
    if pick is None and useful:
        pick = useful[-1]
    if pick is None and lines:
        pick = lines[-1]
    return redact(pick or "", secrets)[:300]


def _shq(s: str) -> str:
    return "'" + s.replace("'", "'\\''") + "'"


def parse_routes(output: str) -> list[dict[str, str]]:
    routes = []
    for raw in (output or "").splitlines():
        parts = raw.split()
        if not parts or parts[0] in ("local", "broadcast", "multicast", "anycast", "unreachable",
                                     "blackhole", "prohibit", "throw"):
            continue
        dst = parts[0]
        if dst == "default":
            dst = "0.0.0.0/0"
        try:
            net = ipaddress.ip_network(dst if "/" in dst else f"{dst}/32", strict=False)
        except ValueError:
            continue
        if net.version != 4:
            continue
        table = "main"
        if "table" in parts:
            idx = parts.index("table")
            if idx + 1 < len(parts):
                table = parts[idx + 1]
        if table in ("local",):
            continue
        routes.append({"dst": str(net), "table": table})
    seen = set()
    out = []
    for r in routes:
        key = (r["dst"], r["table"])
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def parse_addr(output: str) -> str | None:
    m = re.search(r"\binet\s+(\d+\.\d+\.\d+\.\d+)/\d+", output or "")
    if m:
        return m.group(1)
    m = re.search(r"^ADDR\s+(\d+\.\d+\.\d+\.\d+)/\d+", output or "", re.M)
    return m.group(1) if m else None


def _split_push_options(payload: str) -> list[str]:
    parts = payload.split(",")
    if parts and parts[0].strip() == "PUSH_REPLY":
        return parts[1:]
    return parts


def _parse_openvpn_pushed_dns_config(
    log: str,
    *,
    pull_filters: list[tuple[str, str]] | None = None,
) -> OpenVpnDnsConfig:
    cfg = OpenVpnDnsConfig()
    continuing = False
    for match in _PUSH_REPLY_LOG.finditer(log or ""):
        if not continuing:
            cfg = OpenVpnDnsConfig()
        next_continuing = False
        for item in _split_push_options(match.group(1)):
            try:
                tokens = _ovpn_tokenize(item)
            except ValueError:
                continue
            if not tokens:
                continue
            if tokens[0].lower() == "push-continuation":
                if len(tokens) >= 2 and tokens[1] == "2":
                    next_continuing = True
                continue
            if not pull_filter_allows(item, pull_filters):
                continue
            apply_openvpn_dns_tokens(tokens, cfg, pulled=True)
        continuing = next_continuing
    return cfg


def parse_openvpn_pushed_dns(
    log: str,
    *,
    pull_filters: list[tuple[str, str]] | None = None,
) -> list[str]:
    return resolve_openvpn_dns(pushed=_parse_openvpn_pushed_dns_config(log, pull_filters=pull_filters)).entries


def wireguard_ipv4_only(config: str) -> str:
    out = []
    for line in config.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip().lower() in ("address", "allowedips"):
            kept = []
            for part in (p.strip() for p in value.split(",")):
                if not part:
                    continue
                try:
                    if ipaddress.ip_interface(part).version == 4:
                        kept.append(part)
                except ValueError:
                    kept.append(part)
            if not kept:
                continue
            line = f"{key.strip()} = {', '.join(kept)}"
        out.append(line)
    return "\n".join(out) + "\n"


def wireguard_peers_without_keepalive(config: str) -> list[str]:
    peers: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    for line in config.splitlines():
        s = line.strip()
        if s.lower() == "[peer]":
            current = {}
            peers.append(current)
            continue
        if s.startswith("["):
            current = None
            continue
        if current is not None and "=" in s:
            k, v = (x.strip() for x in s.split("=", 1))
            current[k.lower()] = v
    return [p["publickey"] for p in peers if "publickey" in p
            and p.get("persistentkeepalive", "off").lower() in ("off", "0")]


Sleep = Callable[[float], Awaitable[Any]]


class VpnTunnel:
    def __init__(self, backend, spec: VpnSpec, *, connect_timeout: float = 45.0, poll: float = 1.0,
                 sleep: Sleep | None = None, clock: Callable[[], float] | None = None) -> None:
        self.backend = backend
        self.spec = spec
        self.connect_timeout = connect_timeout
        self.poll = poll
        self._sleep = sleep or asyncio.sleep
        self._clock = clock or time.monotonic
        self.interface = spec.interface
        self.status = "disconnected"
        self.tunnel_ip: str | None = None
        self.routes: list[str] = []
        self.dns: list[str] = []
        self.endpoint_ip: str | None = None
        self.error: str | None = None
        self.notes: list[str] = []
        self.output = ""
        self._gateway: tuple[str, str] | None = None
        self._ipv6 = True
        self._killswitch: list[dict[str, str]] = []
        self._dns_needs_rollback = False

    @property
    def secrets(self) -> list[str]:
        return self.spec.secrets()

    async def _sh(self, script: str) -> tuple[int, str]:
        res = await self.backend.run(script)
        return int(getattr(res, "exit_code", 0) or 0), str(getattr(res, "output", "") or "")

    def state(self) -> dict[str, Any]:
        from ..repositories import ids
        return {"status": self.status, "profile_id": self.spec.profile_id, "kind": self.spec.kind,
                "interface": self.interface, "tunnel_ip": self.tunnel_ip, "routes": list(self.routes),
                "error": self.error, "updated_at": ids.now_iso()}

    def _fail(self, message: str) -> VpnError:
        self.status = "failed"
        self.error = redact(message, self.secrets)
        return VpnError(self.error)

    async def preflight(self) -> None:
        binary = "openvpn" if self.spec.kind == OPENVPN else "wg-quick"
        extra = "" if self.spec.kind == OPENVPN else "command -v wg >/dev/null 2>&1 || echo NO_CLIENT; "
        script = (
            f"command -v {binary} >/dev/null 2>&1 || echo NO_CLIENT; {extra}"
            "if [ -c /dev/net/tun ]; then "
            "ip tuntap add dev rcprobe0 mode tun >/dev/null 2>&1 "
            "&& ip tuntap del dev rcprobe0 mode tun >/dev/null 2>&1 || echo NO_NET_ADMIN; "
            "else echo NO_TUN; fi; "
            "ip -4 route show default 2>/dev/null | head -n 1 | sed 's/^/GW /'; "
            "echo \"V6 $(cat /proc/sys/net/ipv6/conf/all/disable_ipv6 2>/dev/null || echo 1)\"; "
            "echo PREFLIGHT_DONE"
        )
        _, out = await self._sh(script)
        if "PREFLIGHT_DONE" not in out:
            raise self._fail("Could not run the VPN preflight inside the Kali container: "
                             + (last_useful_line(out, self.secrets) or "no output"))
        if "NO_CLIENT" in out:
            raise self._fail(f"The Kali image for this session does not include the {self.spec.label} "
                             f"client. {IMAGE_HINT}")
        if "NO_TUN" in out:
            raise self._fail("The session container has no /dev/net/tun, so the tunnel cannot start. The "
                             "execution host must provide the tun device (on Linux: modprobe tun).")
        if "NO_NET_ADMIN" in out:
            raise self._fail("The session container may not create network interfaces (NET_ADMIN was not "
                             "granted), so the tunnel cannot start.")
        for line in out.splitlines():
            if line.startswith("GW "):
                parts = line[3:].split()
                gw = parts[parts.index("via") + 1] if "via" in parts else None
                dev = parts[parts.index("dev") + 1] if "dev" in parts else None
                if gw and dev:
                    self._gateway = (gw, dev)
            elif line.startswith("V6 "):
                self._ipv6 = line[3:].strip() == "0"

    async def connect(self) -> None:
        self.status = "connecting"
        self.error = None
        self.dns = []
        self._dns_needs_rollback = False
        await self.preflight()
        await self._write_files()
        try:
            if self.spec.kind == OPENVPN:
                await self._connect_openvpn()
            else:
                await self._connect_wireguard()
            await self._read_facts()
            await self._apply_killswitch()
            await self._sh(f"rm -f {VPN_DIR}/client.ovpn {VPN_DIR}/auth {self._wg_conf()}")
        except BaseException as exc:
            rb_err: str | None = None
            retried_rollback = False
            try:
                if self._dns_needs_rollback:
                    retried_rollback = True
                    rb_err = await self._rollback_dns()
            except Exception as rb_exc:
                rb_err = redact(str(rb_exc), self.secrets) or type(rb_exc).__name__
            finally:
                try:
                    await self.stop()
                except Exception:
                    pass
            if isinstance(exc, VpnError):
                marker = " (rollback restore also failed:"
                if rb_err:
                    base_msg = str(exc).split(marker, 1)[0]
                    raise self._fail(f"{base_msg} (rollback restore also failed: {rb_err})") from exc
                if retried_rollback and marker in str(exc):
                    base_msg = str(exc).split(marker, 1)[0]
                    raise self._fail(base_msg) from exc
            elif rb_err:
                self.error = redact(f"Could not roll back {RESOLV_CONF}: {rb_err}", self.secrets)
            raise
        self._dns_needs_rollback = False
        self.status = "connected"

    async def _write_files(self) -> None:
        await self._sh(f"mkdir -p {VPN_DIR} && chmod 700 {VPN_DIR}")
        if self.spec.kind == OPENVPN:
            await self.backend.write_secret(f"{VPN_DIR}/client.ovpn", self.spec.config.encode())
            if self.spec.uses_credentials:
                creds = f"{self.spec.username}\n{self.spec.password}\n".encode()
                await self.backend.write_secret(f"{VPN_DIR}/auth", creds)
        else:
            config = self.spec.config if self._ipv6 else wireguard_ipv4_only(self.spec.config)
            if not self._ipv6 and config != self.spec.config:
                self.notes.append("IPv6 is off in the container, so the IPv6 parts of the config were skipped.")
            await self.backend.write_secret(f"{VPN_DIR}/{self.interface}.conf", config.encode())

    def _openvpn_command(self) -> str:
        auth = f"--auth-user-pass {VPN_DIR}/auth " if self.spec.uses_credentials else ""
        return (f"openvpn --config {VPN_DIR}/client.ovpn --dev {self.interface} --dev-type tun "
                f"--script-security 1 {auth}--auth-retry none --connect-retry-max 2 --verb 3 "
                f"--daemon rcvpn --log {VPN_DIR}/openvpn.log --writepid {VPN_DIR}/openvpn.pid")

    async def _connect_openvpn(self) -> None:
        script = (
            f"{self._stop_openvpn_script()} rm -f {VPN_DIR}/openvpn.log {VPN_DIR}/openvpn.pid; "
            f"{self._openvpn_command()} 2>&1; echo EXIT=$?"
        )
        _, out = await self._sh(script)
        self.output = out
        m = re.search(r"EXIT=(\d+)", out)
        if not m or m.group(1) != "0":
            raise self._fail("The OpenVPN client did not start: "
                             + (last_useful_line(out, self.secrets) or "no output"))
        deadline = self._clock() + self.connect_timeout
        status = (f"ip -4 -o addr show dev {self.interface} 2>/dev/null; echo @@PID; "
                  f"p=$(cat {VPN_DIR}/openvpn.pid 2>/dev/null); "
                  "[ -n \"$p\" ] && kill -0 \"$p\" 2>/dev/null && echo ALIVE; "
                  f"echo @@LOG; tail -n 80 {VPN_DIR}/openvpn.log 2>/dev/null")
        polls = 0
        while True:
            _, out = await self._sh(status)
            polls += 1
            log = out.split("@@LOG", 1)[1] if "@@LOG" in out else ""
            self.output = log
            if "AUTH_FAILED" in log:
                raise self._fail("The VPN server rejected the username or password (AUTH_FAILED).")
            if "Initialization Sequence Completed" in log and parse_addr(out):
                for m in _ENDPOINT_LOG.finditer(log):
                    self.endpoint_ip = m.group(1)
                cfg_dns = parse_openvpn_config_dns(self.spec.config)
                if cfg_dns.route_nopull:
                    pushed_dns_cfg = OpenVpnDnsConfig()
                else:
                    _, push_out = await self._sh(f"grep 'PUSH_REPLY' {VPN_DIR}/openvpn.log 2>/dev/null; true")
                    pushed_dns_cfg = _parse_openvpn_pushed_dns_config(
                        push_out if "PUSH_REPLY" in push_out else log,
                        pull_filters=cfg_dns.pull_filters,
                    )
                resolved = resolve_openvpn_dns(
                    pushed=pushed_dns_cfg,
                    static=cfg_dns,
                )
                resolved_dns = resolved.entries
                if not cfg_dns.has_dns and "dns" in self.spec.summary:
                    summary_static = [d for d in (self.spec.summary.get("dns") or []) if isinstance(d, str)]
                    resolved_dns = resolved_dns + summary_static
                if resolved.skipped_scoped:
                    note = (
                        "Skipped domain-scoped OpenVPN DNS server entries: "
                        "/etc/resolv.conf cannot restrict a nameserver to specific domains."
                    )
                    if note not in self.notes:
                        self.notes.append(note)
                if resolved.skipped_transport:
                    note = (
                        "Skipped OpenVPN DNS server entries using a non-plain transport: "
                        "/etc/resolv.conf only supports plain DNS."
                    )
                    if note not in self.notes:
                        self.notes.append(note)
                if resolved.skipped_dnssec:
                    note = (
                        "Skipped OpenVPN DNS server entries requiring DNSSEC: "
                        "/etc/resolv.conf cannot enforce DNSSEC validation."
                    )
                    if note not in self.notes:
                        self.notes.append(note)
                await self._apply_dns(resolved_dns)
                return
            alive = "ALIVE" in out.split("@@LOG", 1)[0]
            if not alive and polls > 1:
                raise self._fail("The OpenVPN client exited before the tunnel came up. Last client log line: "
                                 + (last_useful_line(log, self.secrets) or "none"))
            if self._clock() >= deadline:
                raise self._fail(f"The tunnel did not come up within {int(self.connect_timeout)} seconds. "
                                 "Last client log line: " + (last_useful_line(log, self.secrets) or "none"))
            await self._sleep(self.poll)

    def _stop_openvpn_script(self) -> str:
        return (f"p=$(cat {VPN_DIR}/openvpn.pid 2>/dev/null); [ -n \"$p\" ] && kill \"$p\" 2>/dev/null; "
                "pkill -x openvpn 2>/dev/null; "
                "for i in $(seq 1 25); do pgrep -x openvpn >/dev/null 2>&1 || break; sleep 0.2; done; "
                "pkill -9 -x openvpn 2>/dev/null; "
                f"ip link del {self.interface} 2>/dev/null; true;")

    def _wg_conf(self) -> str:
        return f"{VPN_DIR}/{self.interface}.conf"

    async def _connect_wireguard(self) -> None:
        conf = self._wg_conf()
        script = (f"wg-quick down {conf} >/dev/null 2>&1; ip link del {self.interface} 2>/dev/null; "
                  f"wg-quick up {conf} > {VPN_DIR}/wg.log 2>&1; echo EXIT=$?; cat {VPN_DIR}/wg.log")
        _, out = await self._sh(script)
        self.output = out
        m = re.search(r"EXIT=(\d+)", out)
        if not m or m.group(1) != "0":
            raise self._fail("wg-quick could not bring up the WireGuard interface: "
                             + (last_useful_line(out, self.secrets) or "no output"))
        for pub in wireguard_peers_without_keepalive(self.spec.config):
            await self._sh(f"wg set {self.interface} peer {_shq(pub)} persistent-keepalive {DEFAULT_KEEPALIVE}")
        await self._apply_dns()
        deadline = self._clock() + self.connect_timeout
        while True:
            _, out = await self._sh(f"wg show {self.interface} latest-handshakes 2>/dev/null")
            if any(int(p[-1]) > 0 for p in (ln.split() for ln in out.splitlines()) if p and p[-1].isdigit()):
                _, eps = await self._sh(f"wg show {self.interface} endpoints 2>/dev/null")
                m = re.search(r"\s\[?([0-9A-Fa-f.:]+?)\]?:(\d+)\s*$", eps.splitlines()[0] if eps.strip() else "")
                if m:
                    self.endpoint_ip = m.group(1)
                return
            if self._clock() >= deadline:
                host = self.spec.summary.get("remote_host") or "the endpoint"
                port = self.spec.summary.get("remote_port")
                where = f"{host}:{port}" if port else host
                raise self._fail(f"WireGuard did not complete a handshake with {where} within "
                                 f"{int(self.connect_timeout)} seconds. Check the endpoint address, the keys, "
                                 "and that the UDP port is reachable from the execution host.")
            await self._sleep(self.poll)

    async def _apply_dns(self, dns: list[str] | None = None) -> None:
        raw = self.spec.summary.get("dns") or [] if dns is None else dns
        servers: list[str] = []
        seen_servers: set[str] = set()
        search: list[str] = []
        seen_search: set[str] = set()
        skipped_ipv6 = False
        for entry in raw:
            if not isinstance(entry, str):
                continue
            d = entry.strip()
            if _is_ip(d):
                norm = str(ipaddress.ip_address(d))
                if ":" in norm and not self._ipv6:
                    skipped_ipv6 = True
                    continue
                if norm not in seen_servers:
                    seen_servers.add(norm)
                    servers.append(norm)
            elif is_dns_domain(d):
                key = d.lower()
                if key not in seen_search:
                    seen_search.add(key)
                    search.append(d)
        if skipped_ipv6:
            self.notes.append("IPv6 is off in the container, so IPv6 DNS servers were skipped.")
        if not servers and not search:
            return
        orig = f"{VPN_DIR}/resolv.conf.orig"
        orig_tmp = f"{orig}.tmp"
        backup = (
            f"if [ ! -f {orig} ]; then "
            f"(cp {RESOLV_CONF} {orig_tmp} && mv -f {orig_tmp} {orig}) "
            f"|| {{ rm -f {orig_tmp}; exit 1; }}; fi"
        )
        self._dns_needs_rollback = True
        try:
            if servers:
                lines = [f"nameserver {d}" for d in servers]
                if search:
                    lines.append("search " + " ".join(search))
                body = "\n".join(lines)
                rc, out = await self._sh(f"{backup} && printf '%s\\n' {_shq(body)} > {RESOLV_CONF}")
            else:
                search_line = "search " + " ".join(search)
                staged = f"{VPN_DIR}/resolv.conf.new"
                rc, out = await self._sh(
                    f"{backup} && "
                    f"{{ (grep -E '^[[:space:]]*nameserver[[:space:]]' {orig}; rc=$?; [ \"$rc\" -le 1 ]) "
                    f"&& printf '%s\\n' {_shq(search_line)}; }} > {staged} "
                    f"&& cat {staged} > {RESOLV_CONF} && rm -f {staged} "
                    f"|| {{ rm -f {staged}; exit 1; }}"
                )
        except BaseException:
            try:
                rb_err = await self._rollback_dns()
            except Exception as rb_exc:
                rb_err = redact(str(rb_exc), self.secrets) or type(rb_exc).__name__
            if rb_err:
                self.error = redact(f"Could not roll back {RESOLV_CONF}: {rb_err}", self.secrets)
            raise
        if rc != 0:
            detail = last_useful_line(out, self.secrets) or f"exit {rc}"
            try:
                rb_err = await self._rollback_dns()
            except Exception as rb_exc:
                rb_err = redact(str(rb_exc), self.secrets) or type(rb_exc).__name__
            if rb_err:
                detail = f"{detail} (rollback restore also failed: {rb_err})"
            raise self._fail(f"Could not update {RESOLV_CONF} for the VPN: {detail}")
        self.dns = servers + search

    async def _read_facts(self) -> None:
        _, out = await self._sh(f"ip -4 -o addr show dev {self.interface} 2>/dev/null; echo @@ROUTES; "
                                f"ip -4 route show table all dev {self.interface} 2>/dev/null")
        head, _, tail = out.partition("@@ROUTES")
        self.tunnel_ip = parse_addr(head)
        if not self.tunnel_ip:
            raise self._fail(f"The {self.spec.label} client reported success, but {self.interface} has no "
                             "IPv4 address.")
        self._killswitch = parse_routes(tail)
        self.routes = [r["dst"] for r in self._killswitch]

    async def _apply_killswitch(self) -> None:
        cmds = []
        if self.endpoint_ip and self._gateway and _is_ip(self.endpoint_ip) and ":" not in self.endpoint_ip:
            gw, dev = self._gateway
            cmds.append(f"ip route replace {self.endpoint_ip}/32 via {gw} dev {dev} metric {PIN_METRIC}")
        for r in self._killswitch:
            dst = "default" if r["dst"] == "0.0.0.0/0" else r["dst"]
            table = "" if r["table"] == "main" else f" table {r['table']}"
            cmds.append(f"ip route replace unreachable {dst} metric {KILL_METRIC}{table}")
        if cmds:
            await self._sh("; ".join(f"{c} 2>/dev/null" for c in cmds) + "; true")

    async def healthy(self) -> tuple[bool, str]:
        if self.spec.kind == OPENVPN:
            script = (f"ip -4 -o addr show dev {self.interface} 2>/dev/null | awk '{{print \"ADDR \" $4}}'; "
                      f"p=$(cat {VPN_DIR}/openvpn.pid 2>/dev/null); "
                      "[ -n \"$p\" ] && kill -0 \"$p\" 2>/dev/null && echo ALIVE; "
                      f"echo @@LOG; tail -n 80 {VPN_DIR}/openvpn.log 2>/dev/null; true")
        else:
            script = (f"ip -4 -o addr show dev {self.interface} 2>/dev/null | awk '{{print \"ADDR \" $4}}'; "
                      f"wg show {self.interface} latest-handshakes 2>/dev/null | awk '{{print \"HS \" $2}}'; "
                      "echo \"NOW $(date +%s)\"")
        _, out = await self._sh(script)
        head, _, log = out.partition("@@LOG")
        if not re.search(r"^ADDR\s+\d", head, re.M):
            return False, f"{self.interface} is gone"
        if self.spec.kind == OPENVPN:
            if "ALIVE" not in head:
                return False, "the OpenVPN client stopped"
            if openvpn_log_reconnecting(log):
                return False, "OpenVPN is reconnecting to the server"
            return True, ""
        now = re.search(r"^NOW\s+(\d+)", out, re.M)
        stamps = [int(x) for x in re.findall(r"^HS\s+(\d+)", out, re.M)]
        latest = max(stamps) if stamps else 0
        if now and latest and int(now.group(1)) - latest > STALE_HANDSHAKE_SEC:
            return False, f"no WireGuard handshake for {int(now.group(1)) - latest} seconds"
        if not latest:
            return False, "WireGuard has no handshake with the server"
        return True, ""

    def _wg_cleanup_script(self) -> str:
        tables = sorted({
            r["table"] for r in self._killswitch
            if r.get("table") not in ("main", "local", "default", "")
            and re.fullmatch(r"[A-Za-z0-9_.-]+", r["table"])
        })
        parts = [
            f"wg-quick down {self._wg_conf()} >/dev/null 2>&1",
            f"fw=$(wg show {self.interface} fwmark 2>/dev/null)",
            (
                "removed_rule=0; "
                'if [ -n "$fw" ] && [ "$fw" != "off" ]; then '
                'tbl=$(printf "%d" "$fw" 2>/dev/null || printf "%s" "$fw"); '
                'for _ in 1 2 3 4 5; do ip -4 rule del not fwmark "$fw" table "$tbl" 2>/dev/null || break; '
                "removed_rule=1; done; "
                'for _ in 1 2 3 4 5; do ip -6 rule del not fwmark "$fw" table "$tbl" 2>/dev/null || break; '
                "removed_rule=1; done; "
                'ip -4 route flush table "$tbl" 2>/dev/null; '
                'ip -6 route flush table "$tbl" 2>/dev/null; '
                "fi"
            ),
        ]
        for table in tables:
            qt = _shq(table)
            parts.append(
                f"for _ in 1 2 3 4 5; do ip -4 rule del table {qt} 2>/dev/null || break; "
                "removed_rule=1; done; "
                f"for _ in 1 2 3 4 5; do ip -6 rule del table {qt} 2>/dev/null || break; "
                "removed_rule=1; done; "
                f"ip -4 route flush table {qt} 2>/dev/null; "
                f"ip -6 route flush table {qt} 2>/dev/null"
            )
        parts.append(
            'if [ "$removed_rule" = "1" ]; then '
            "for _ in 1 2 3 4 5; do ip -4 rule del table main suppress_prefixlength 0 2>/dev/null || break; done; "
            "for _ in 1 2 3 4 5; do ip -6 rule del table main suppress_prefixlength 0 2>/dev/null || break; done; "
            "fi"
        )
        parts.append(f"ip link del {self.interface} 2>/dev/null; true")
        return "; ".join(parts)

    async def stop(self) -> None:
        if self.spec.kind == OPENVPN:
            await self._sh(self._stop_openvpn_script())
        else:
            await self._sh(self._wg_cleanup_script())

    async def _rollback_dns(self) -> str | None:
        orig = f"{VPN_DIR}/resolv.conf.orig"
        rc, out = await self._sh(f"if [ -f {orig} ]; then cat {orig} > {RESOLV_CONF}; fi")
        if rc != 0:
            return last_useful_line(out, self.secrets) or f"exit {rc}"
        self._dns_needs_rollback = False
        self.dns = []
        return None

    async def _restore_dns(self, *, cleanup: bool = False) -> None:
        orig = f"{VPN_DIR}/resolv.conf.orig"
        restore = f"if [ -f {orig} ]; then cat {orig} > {RESOLV_CONF} || exit 1; fi"
        if cleanup:
            secrets_rm = f"rm -f {VPN_DIR}/client.ovpn {VPN_DIR}/auth {self._wg_conf()}"
            script = f"{secrets_rm}; {restore}; rm -rf {VPN_DIR}; true"
        else:
            script = restore
        rc, out = await self._sh(script)
        if rc != 0:
            detail = last_useful_line(out, self.secrets) or f"exit {rc}"
            raise self._fail(f"Could not restore {RESOLV_CONF} from the saved VPN backup: {detail}")
        self._dns_needs_rollback = False
        self.dns = []

    async def reconnect(self) -> None:
        await self.stop()
        await self._restore_dns()
        await self.connect()

    async def disconnect(self, *, should_abort: Callable[[], bool] | None = None) -> None:
        if should_abort is not None and should_abort():
            return
        try:
            await self.stop()
        finally:
            if should_abort is None or not should_abort():
                await self._restore_dns(cleanup=True)
        if should_abort is None or not should_abort():
            self.status = "disconnected"


def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


async def test_profile(spec: VpnSpec, *, image: str, server=None, server_secret: str | None = None,
                       timeout: float = 45.0) -> dict[str, Any]:
    from ..config import settings
    from ..schemas import ExecutionSettings
    from .execution import build_backend

    if settings.run_mode != "live":
        return {"ok": False, "status": "failed", "output": "",
                "error": "Live execution is off (run mode sim), so no tunnel was started."}
    name = f"redcell-vpntest-{uuid.uuid4().hex[:10]}"
    backend = build_backend(ExecutionSettings(docker_image=image), server=server, server_secret=server_secret,
                            name=name, vpn=spec.kind)
    tunnel = VpnTunnel(backend, spec, connect_timeout=timeout)
    started = False
    try:
        try:
            await backend.start()
            started = True
        except Exception as exc:
            return {"ok": False, "status": "failed", "output": "",
                    "error": redact(f"The test container could not start: {exc}", spec.secrets())[:400]}
        try:
            await tunnel.connect()
        except VpnError as exc:
            return {"ok": False, "status": "failed", "error": str(exc),
                    "output": _tail(tunnel.output, spec.secrets())}
        lines = [f"{spec.label} connected on {tunnel.interface}", f"tunnel address {tunnel.tunnel_ip}"]
        if tunnel.routes:
            lines.append("routes " + ", ".join(tunnel.routes))
        lines.extend(tunnel.notes)
        return {"ok": True, "status": "connected", "interface": tunnel.interface,
                "tunnel_ip": tunnel.tunnel_ip, "routes": tunnel.routes, "output": "\n".join(lines)}
    finally:
        if started:
            try:
                await tunnel.disconnect()
            except Exception:
                pass
        try:
            await backend.destroy()
        except Exception:
            pass


def _tail(text: str, secrets: list[str], lines: int = 20) -> str:
    body = [ln for ln in (text or "").splitlines() if ln.strip() and not ln.startswith(("EXIT=", "@@"))]
    return redact("\n".join(body[-lines:]), secrets)[:3000]
