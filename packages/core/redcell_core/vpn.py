from __future__ import annotations

import base64
import binascii
import ipaddress
import re
from dataclasses import dataclass, field

OPENVPN = "openvpn"
WIREGUARD = "wireguard"
KINDS = (OPENVPN, WIREGUARD)

MAX_CONFIG_BYTES = 512 * 1024


class VpnConfigError(ValueError):
    pass


@dataclass
class OpenVpnDnsServer:
    priority: int
    addresses: list[str] = field(default_factory=list)
    resolve_domains: list[str] = field(default_factory=list)
    transport: str | None = None
    dnssec: str | None = None

    @property
    def is_domain_scoped(self) -> bool:
        return bool(self.resolve_domains)

    @property
    def is_non_plain_transport(self) -> bool:
        return self.transport is not None and self.transport != "plain"

    @property
    def requires_dnssec(self) -> bool:
        return self.dnssec == "yes"


@dataclass
class ResolvedOpenVpnDns:
    entries: list[str] = field(default_factory=list)
    skipped_scoped: bool = False
    skipped_transport: bool = False
    skipped_dnssec: bool = False


@dataclass
class OpenVpnDnsConfig:
    server_records: dict[int, OpenVpnDnsServer] = field(default_factory=dict)
    legacy_servers: list[str] = field(default_factory=list)
    domains: list[str] = field(default_factory=list)
    pull_filters: list[tuple[str, str]] = field(default_factory=list)
    route_nopull: bool = False

    @property
    def has_dns(self) -> bool:
        return bool(self.server_records or self.legacy_servers or self.domains)


@dataclass
class ParsedConfig:
    kind: str
    config: str
    summary: dict
    warnings: list[str] = field(default_factory=list)
    username: str | None = None
    password: str | None = None


OVPN_INLINE_TAGS = frozenset({
    "ca", "cert", "key", "tls-auth", "tls-crypt", "tls-crypt-v2", "pkcs12", "extra-certs",
    "secret", "crl-verify", "dh", "peer-fingerprint", "http-proxy-user-pass", "auth-user-pass",
})

OVPN_FILE_DIRECTIVES = frozenset({
    "ca", "cert", "key", "tls-auth", "tls-crypt", "tls-crypt-v2", "pkcs12", "extra-certs",
    "secret", "crl-verify", "dh", "capath", "http-proxy-user-pass",
})

OVPN_SCRIPT_HOOKS = frozenset({
    "up", "down", "down-pre", "route-up", "route-pre-down", "ipchange", "learn-address",
    "tls-verify", "auth-user-pass-verify", "client-connect", "client-disconnect",
})

OVPN_MANAGED = frozenset({
    "management", "management-client-auth", "management-hold", "management-query-passwords",
    "management-query-proxy", "management-query-remote", "management-forget-disconnect",
    "management-signal", "management-external-key", "management-external-cert",
    "management-up-down", "management-client", "management-log-cache", "management-client-user",
    "management-client-group", "iproute", "log", "log-append", "status", "status-version",
    "writepid", "daemon", "syslog", "cd", "chroot", "tmp-dir", "tls-export-cert", "dev",
    "dev-type", "dev-node", "script-security", "auth-user-pass", "auth-retry",
})

OVPN_WINDOWS_ONLY = frozenset({
    "block-outside-dns", "register-dns", "ip-win32", "route-method", "tap-sleep", "dhcp-renew",
    "dhcp-release", "show-net-up", "win-sys", "allow-nonadmin", "windows-driver", "service",
})

OVPN_REJECTED = {
    "plugin": "loads a plugin library on the host running the client",
    "config": "includes another file",
    "pkcs11-providers": "loads a PKCS#11 library",
    "pkcs11-id": "needs a hardware token",
    "pkcs11-id-management": "needs a hardware token",
    "engine": "loads an OpenSSL engine library",
    "providers": "loads OpenSSL provider modules",
    "askpass": "needs a private key passphrase typed at a prompt",
    "cryptoapicert": "uses the Windows certificate store",
    "tls-server": "is a server option",
    "server": "is a server option",
    "server-bridge": "is a server option",
    "client-config-dir": "is a server option",
    "ifconfig-pool": "is a server option",
    "duplicate-cn": "is a server option",
}

_OVPN_UDP = {"udp", "udp4", "udp6"}


def detect_kind(text: str) -> str:
    for raw in text.splitlines():
        line = raw.strip().lower()
        if line in ("[interface]", "[peer]"):
            return WIREGUARD
    return OPENVPN


def parse(text: str, kind: str | None = None, *, username: str | None = None,
          password: str | None = None) -> ParsedConfig:
    text = _as_text(text)
    kind = (kind or detect_kind(text)).lower()
    if kind == OPENVPN:
        return parse_openvpn(text, username=username, password=password)
    if kind == WIREGUARD:
        return parse_wireguard(text)
    raise VpnConfigError("The VPN type must be openvpn or wireguard.")


def _as_text(text: str | bytes) -> str:
    if isinstance(text, bytes):
        try:
            text = text.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise VpnConfigError("The file is not a text VPN config.") from exc
    if not text or not text.strip():
        raise VpnConfigError("The config is empty.")
    if len(text.encode("utf-8")) > MAX_CONFIG_BYTES:
        raise VpnConfigError("The config is larger than 512 KB.")
    if "\x00" in text:
        raise VpnConfigError("The file is not a text VPN config.")
    return text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")


def _ovpn_tokenize(line: str) -> list[str]:
    tokens: list[str] = []
    buf: list[str] = []
    state = "initial"
    backslash = False
    for ch in line:
        if not backslash and ch == "\\" and state != "squote":
            backslash = True
            continue
        if state == "initial":
            if not ch.isspace():
                if not backslash and ch in "#;":
                    break
                if not backslash and ch == '"':
                    state = "dquote"
                elif not backslash and ch == "'":
                    state = "squote"
                else:
                    buf.append(ch)
                    state = "unquoted"
        elif state == "unquoted":
            if not backslash and ch.isspace():
                tokens.append("".join(buf))
                buf = []
                state = "initial"
            else:
                buf.append(ch)
        elif state == "dquote":
            if not backslash and ch == '"':
                tokens.append("".join(buf))
                buf = []
                state = "initial"
            else:
                buf.append(ch)
        elif state == "squote":
            if ch == "'":
                tokens.append("".join(buf))
                buf = []
                state = "initial"
            else:
                buf.append(ch)
        backslash = False
    if backslash:
        raise ValueError("Trailing backslash")
    if state == "dquote":
        raise ValueError('No closing quotation (")')
    if state == "squote":
        raise ValueError("No closing single quotation (')")
    if state == "unquoted":
        tokens.append("".join(buf))
    return tokens


def _ovpn_tokens(line: str) -> list[str]:
    try:
        return _ovpn_tokenize(line)
    except ValueError as exc:
        raise VpnConfigError(f"Could not read the line: {line[:80]}") from exc


def _strip_dashes(name: str) -> str:
    return name[2:] if name.startswith("--") else name


def parse_openvpn(text: str, *, username: str | None = None, password: str | None = None) -> ParsedConfig:
    kept: list[str] = []
    warnings: list[str] = []
    inline: dict[str, str] = {}
    remotes: list[tuple[str, str | None, str | None]] = []
    state = {"port": None, "proto": None, "client": False, "pull": False, "tls_client": False,
             "needs_auth": False, "redirect": False, "routes": []}
    dns_cfg = OpenVpnDnsConfig()
    lines = text.split("\n")
    i = 0
    in_connection = False
    while i < len(lines):
        raw = lines[i]
        line = raw.strip()
        i += 1
        if not line or line[0] in "#;":
            kept.append(raw)
            continue
        tag = re.fullmatch(r"<\s*(/?)\s*([A-Za-z0-9-]+)\s*>", line)
        if tag:
            closing, name = tag.group(1) == "/", tag.group(2).lower()
            if name == "connection":
                if closing:
                    if not in_connection:
                        raise VpnConfigError("A </connection> block closes without an opening tag.")
                    in_connection = False
                else:
                    if in_connection:
                        raise VpnConfigError("A <connection> block is nested inside another.")
                    in_connection = True
                kept.append(raw)
                continue
            if closing:
                raise VpnConfigError(f"The </{name}> tag closes a block that was never opened.")
            if name not in OVPN_INLINE_TAGS:
                raise VpnConfigError(f"The inline block <{name}> is not supported.")
            body: list[str] = []
            closed = False
            while i < len(lines):
                inner = lines[i]
                i += 1
                if re.fullmatch(rf"\s*<\s*/\s*{re.escape(name)}\s*>\s*", inner, flags=re.IGNORECASE):
                    closed = True
                    break
                body.append(inner)
            if not closed:
                raise VpnConfigError(f"The inline block <{name}> is never closed.")
            content = "\n".join(body).strip("\n")
            if name == "auth-user-pass":
                creds = [x.strip() for x in content.split("\n") if x.strip()]
                if not username and creds:
                    username = creds[0]
                if not password and len(creds) > 1:
                    password = creds[1]
                state["needs_auth"] = True
                warnings.append("Moved the inline auth-user-pass credentials into encrypted storage.")
                continue
            if name == "http-proxy-user-pass":
                raise VpnConfigError("Connecting through an authenticated HTTP proxy is not supported.")
            inline[name] = content
            kept.append(f"<{name}>")
            kept.extend(body)
            kept.append(f"</{name}>")
            continue
        tokens = _ovpn_tokens(line)
        if not tokens:
            kept.append(raw)
            continue
        name = _strip_dashes(tokens[0]).lower()
        args = tokens[1:]
        if name in OVPN_REJECTED:
            raise VpnConfigError(f"The directive '{name}' is not allowed: it {OVPN_REJECTED[name]}.")
        if name == "mode" and args and args[0].lower() == "server":
            raise VpnConfigError("This is a server config. Upload the client config from your VPN provider.")
        if name in OVPN_SCRIPT_HOOKS:
            warnings.append(f"Removed '{name}': scripts never run.")
            continue
        if name in ("dev", "dev-type") and args and args[0].lower().startswith("tap"):
            raise VpnConfigError("Only tun devices are supported, not tap.")
        if name == "auth-user-pass":
            state["needs_auth"] = True
            if args and args[0] != "[inline]":
                warnings.append("Replaced the auth-user-pass file reference with the stored credentials.")
            continue
        if name == "script-security":
            if args and args[0].isdigit() and int(args[0]) > 1:
                warnings.append(f"Lowered 'script-security {args[0]}' to 1: scripts never run.")
            continue
        if name in OVPN_MANAGED:
            if name not in ("dev", "dev-type", "auth-retry"):
                warnings.append(f"Removed '{name}': REDCELL manages it.")
            continue
        if name in OVPN_WINDOWS_ONLY:
            warnings.append(f"Removed '{name}': it only applies on Windows.")
            continue
        if name in OVPN_FILE_DIRECTIVES and args and args[0] != "[inline]":
            raise VpnConfigError(
                f"'{name} {args[0]}' points to a file outside this config. Embed it inline as "
                f"<{name}>...</{name}>, the way provider downloads do.")
        if name == "http-proxy" and len(args) >= 3 and args[2].lower() not in ("auto", "auto-nct", "none"):
            raise VpnConfigError("'http-proxy' points to a credentials file outside this config.")
        if name == "remote":
            if not args:
                raise VpnConfigError("A 'remote' line has no server address.")
            remotes.append((args[0], args[1] if len(args) > 1 else None, args[2] if len(args) > 2 else None))
        elif name in ("port", "rport") and args:
            state["port"] = args[0]
        elif name == "proto" and args:
            state["proto"] = args[0]
        elif name == "client":
            state["client"] = True
        elif name == "pull":
            state["pull"] = True
        elif name == "tls-client":
            state["tls_client"] = True
        elif name == "redirect-gateway":
            state["redirect"] = True
        elif name == "route" and args:
            state["routes"].append(_ovpn_route(args))
        elif name in ("dhcp-option", "dns"):
            apply_openvpn_dns_tokens(tokens, dns_cfg, pulled=False)
        kept.append(raw)
    if in_connection:
        raise VpnConfigError("A <connection> block is never closed.")
    if not remotes:
        raise VpnConfigError("This is not an OpenVPN client config: it has no 'remote' server line.")
    for host, port, _proto in remotes:
        _check_host(host)
        if port is not None and not _valid_port(port):
            raise VpnConfigError(f"The remote port '{port}' is not a valid port.")
    host, port, proto = remotes[0]
    port = port or state["port"] or "1194"
    proto = (proto or state["proto"] or "udp").lower()
    if state["needs_auth"] and not (username and password):
        raise VpnConfigError("This config asks for a username and password. Add them with the profile.")
    resolved = resolve_openvpn_dns(static=dns_cfg)
    if resolved.skipped_scoped:
        warnings.append(
            "Skipped domain-scoped OpenVPN 'dns server' entries: /etc/resolv.conf cannot restrict a nameserver to specific domains."
        )
    if resolved.skipped_transport:
        warnings.append(
            "Skipped OpenVPN 'dns server' entries using a non-plain transport: /etc/resolv.conf only supports plain DNS."
        )
    if resolved.skipped_dnssec:
        warnings.append(
            "Skipped OpenVPN 'dns server' entries requiring DNSSEC: /etc/resolv.conf cannot enforce DNSSEC validation."
        )
    summary = {
        "remote_host": host,
        "remote_port": int(port) if _valid_port(port) else None,
        "protocol": "udp" if proto in _OVPN_UDP else "tcp",
        "remotes": len(remotes),
        "inline": sorted(inline),
        "has_inline_certs": "ca" in inline or "pkcs12" in inline,
        "needs_credentials": bool(state["needs_auth"]),
        "redirect_gateway": bool(state["redirect"]),
        "routes": [r for r in state["routes"] if r],
        "dns": resolved.entries,
        "warnings": warnings,
    }
    return ParsedConfig(kind=OPENVPN, config="\n".join(kept).strip("\n") + "\n", summary=summary,
                        warnings=warnings, username=username or None,
                        password=password if state["needs_auth"] else None)


_DNS_DOMAIN_RE = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\.?$"
)


def is_dns_domain(value: str) -> bool:
    if not value or len(value) > 253:
        return False
    try:
        ipaddress.ip_address(value)
        return False
    except ValueError:
        pass
    return _DNS_DOMAIN_RE.fullmatch(value) is not None


def _parse_dns_server(raw: str, *, allow_port: bool = False) -> str | None:
    value = raw.strip()
    if not value:
        return None
    if allow_port:
        m = re.fullmatch(r"\[([^\]]+)\]:(\d+)", value)
        if m:
            if m.group(2) != "53":
                return None
            try:
                ip = ipaddress.ip_address(m.group(1))
            except ValueError:
                return None
            return str(ip) if ip.version == 6 else None
        if value.count(":") == 1:
            host, port = value.split(":", 1)
            if port != "53":
                return None
            try:
                ip = ipaddress.ip_address(host)
            except ValueError:
                return None
            return str(ip) if ip.version == 4 else None
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


def apply_openvpn_dns_tokens(tokens: list[str], cfg: OpenVpnDnsConfig, *, pulled: bool = False) -> None:
    if not tokens:
        return
    name = _strip_dashes(tokens[0]).lower()
    args = tokens[1:]
    if name == "dhcp-option" and len(args) >= 2:
        opt = args[0].lower()
        if opt in ("dns", "dns6"):
            for item in args[1:]:
                ip = _parse_dns_server(item, allow_port=False)
                if ip is not None:
                    cfg.legacy_servers.append(ip)
        elif opt in ("domain", "domain-search", "adapter_domain_suffix"):
            for item in args[1:]:
                if is_dns_domain(item):
                    cfg.domains.append(item)
    elif name == "dns" and len(args) >= 2:
        sub = args[0].lower()
        if sub == "server" and len(args) >= 4:
            try:
                prio = int(args[1])
            except ValueError:
                return
            min_prio = 0 if pulled else -128
            if not (min_prio <= prio <= 127):
                return
            field_name = args[2].lower()
            if field_name == "address":
                rec = cfg.server_records.setdefault(prio, OpenVpnDnsServer(priority=prio))
                for token in args[3:]:
                    for piece in token.split(","):
                        if not piece.strip():
                            continue
                        ip = _parse_dns_server(piece, allow_port=True)
                        if ip is not None:
                            rec.addresses.append(ip)
            elif field_name == "resolve-domains":
                rec = cfg.server_records.setdefault(prio, OpenVpnDnsServer(priority=prio))
                rec.resolve_domains.extend(item.strip() for item in args[3:] if item.strip())
            elif field_name == "transport":
                rec = cfg.server_records.setdefault(prio, OpenVpnDnsServer(priority=prio))
                rec.transport = args[3].lower()
            elif field_name == "dnssec":
                rec = cfg.server_records.setdefault(prio, OpenVpnDnsServer(priority=prio))
                rec.dnssec = args[3].lower()
            elif field_name == "sni":
                cfg.server_records.setdefault(prio, OpenVpnDnsServer(priority=prio))
        elif sub == "search-domains":
            for item in args[1:]:
                if is_dns_domain(item):
                    cfg.domains.append(item)


def resolve_openvpn_dns(
    *,
    pushed: OpenVpnDnsConfig | None = None,
    static: OpenVpnDnsConfig | None = None,
) -> ResolvedOpenVpnDns:
    merged_records: dict[int, OpenVpnDnsServer] = {}
    if static is not None:
        merged_records.update(static.server_records)
    if pushed is not None:
        merged_records.update(pushed.server_records)
    prioritized: list[tuple[int | None, str]] = []
    skipped_scoped = False
    skipped_transport = False
    skipped_dnssec = False
    for prio in sorted(merged_records):
        rec = merged_records[prio]
        if rec.is_domain_scoped:
            if rec.addresses:
                skipped_scoped = True
            continue
        if rec.is_non_plain_transport:
            if rec.addresses:
                skipped_transport = True
            continue
        if rec.requires_dnssec:
            if rec.addresses:
                skipped_dnssec = True
            continue
        for ip in rec.addresses:
            prioritized.append((prio, ip))
    legacy: list[tuple[int | None, str]] = []
    domains: list[str] = []
    if pushed is not None:
        legacy.extend((None, ip) for ip in pushed.legacy_servers)
        domains.extend(pushed.domains)
    if static is not None:
        legacy.extend((None, ip) for ip in static.legacy_servers)
        domains.extend(static.domains)
    return ResolvedOpenVpnDns(
        entries=merge_dns_entries(prioritized + legacy, domains),
        skipped_scoped=skipped_scoped,
        skipped_transport=skipped_transport,
        skipped_dnssec=skipped_dnssec,
    )


def pull_filter_allows(option: str, filters: list[tuple[str, str]] | None) -> bool:
    if not filters:
        return True
    candidate = option.lstrip()
    for action, pattern in filters:
        if candidate.startswith(pattern):
            return action == "accept"
    return True


def parse_openvpn_config_dns(config: str) -> OpenVpnDnsConfig:
    result = OpenVpnDnsConfig()
    lines = (config or "").splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        i += 1
        if not line or line[0] in "#;":
            continue
        tag = re.fullmatch(r"<\s*(/?)\s*([A-Za-z0-9-]+)\s*>", line)
        if tag:
            closing, tag_name = tag.group(1) == "/", tag.group(2).lower()
            if tag_name == "connection" or closing:
                continue
            if tag_name in OVPN_INLINE_TAGS:
                end_re = re.compile(rf"\s*<\s*/\s*{re.escape(tag_name)}\s*>\s*", flags=re.IGNORECASE)
                while i < len(lines):
                    inner = lines[i]
                    i += 1
                    if end_re.fullmatch(inner):
                        break
                continue
            continue
        try:
            tokens = _ovpn_tokenize(line)
        except ValueError:
            continue
        if not tokens:
            continue
        name = _strip_dashes(tokens[0]).lower()
        args = tokens[1:]
        if name == "pull-filter" and len(args) >= 2 and args[0].lower() in ("accept", "ignore", "reject"):
            result.pull_filters.append((args[0].lower(), args[1]))
        elif name == "route-nopull" and not args:
            result.route_nopull = True
        elif name in ("dhcp-option", "dns"):
            apply_openvpn_dns_tokens(tokens, result, pulled=False)
    return result


def extract_openvpn_dns(tokens: list[str]) -> tuple[list[tuple[int | None, str]], list[str]]:
    cfg = OpenVpnDnsConfig()
    apply_openvpn_dns_tokens(tokens, cfg, pulled=False)
    servers: list[tuple[int | None, str]] = [(None, ip) for ip in cfg.legacy_servers]
    for prio in sorted(cfg.server_records):
        for ip in cfg.server_records[prio].addresses:
            servers.append((prio, ip))
    return servers, cfg.domains


def merge_dns_entries(
    servers: list[tuple[int | None, str]],
    domains: list[str],
    *,
    excluded_priorities: set[int] | None = None,
) -> list[str]:
    excluded = excluded_priorities or set()
    kept_servers = [(prio, ip) for prio, ip in servers if prio is None or prio not in excluded]
    unprioritized = [ip for prio, ip in kept_servers if prio is None]
    prioritized = [
        ip for _, _, ip in sorted((prio, idx, ip) for idx, (prio, ip) in enumerate(kept_servers) if prio is not None)
    ]
    dedup_servers: list[str] = []
    seen_servers: set[str] = set()
    for ip in prioritized + unprioritized:
        if ip not in seen_servers:
            seen_servers.add(ip)
            dedup_servers.append(ip)
    dedup_domains: list[str] = []
    seen_domains: set[str] = set()
    for domain in domains:
        key = domain.lower()
        if key not in seen_domains:
            seen_domains.add(key)
            dedup_domains.append(domain)
    return dedup_servers + dedup_domains


def _ovpn_route(args: list[str]) -> str:
    try:
        if len(args) > 1 and re.fullmatch(r"\d+\.\d+\.\d+\.\d+", args[1]):
            return str(ipaddress.ip_network(f"{args[0]}/{args[1]}", strict=False))
        return str(ipaddress.ip_network(args[0], strict=False))
    except ValueError:
        return ""


def _valid_port(port: str | int | None) -> bool:
    try:
        return 1 <= int(port) <= 65535
    except (TypeError, ValueError):
        return False


_HOST_RE = re.compile(r"[A-Za-z0-9.\-:\[\]_]+")


def _check_host(host: str) -> None:
    if not host or not _HOST_RE.fullmatch(host) or host.startswith("-"):
        raise VpnConfigError(f"The server address '{host[:60]}' is not a valid host name or IP.")


_WG_INTERFACE_KEYS = {"privatekey", "address", "dns", "mtu", "listenport", "table", "fwmark"}
_WG_PEER_KEYS = {"publickey", "presharedkey", "allowedips", "endpoint", "persistentkeepalive"}
_WG_HOOKS = {"preup", "postup", "predown", "postdown"}
_WG_CANONICAL = {
    "privatekey": "PrivateKey", "address": "Address", "dns": "DNS", "mtu": "MTU",
    "listenport": "ListenPort", "table": "Table", "fwmark": "FwMark", "publickey": "PublicKey",
    "presharedkey": "PresharedKey", "allowedips": "AllowedIPs", "endpoint": "Endpoint",
    "persistentkeepalive": "PersistentKeepalive",
}


def _wg_key(value: str, label: str) -> str:
    value = value.strip()
    try:
        raw = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise VpnConfigError(f"The {label} is not a valid WireGuard key.") from exc
    if len(raw) != 32:
        raise VpnConfigError(f"The {label} is not a valid WireGuard key.")
    return value


def _cidrs(value: str, label: str) -> list[str]:
    out = []
    for part in (p.strip() for p in value.split(",")):
        if not part:
            continue
        try:
            out.append(str(ipaddress.ip_interface(part)))
        except ValueError as exc:
            raise VpnConfigError(f"'{part}' in {label} is not a valid address.") from exc
    return out


def _endpoint(value: str) -> tuple[str, int]:
    value = value.strip()
    m = re.fullmatch(r"\[([0-9A-Fa-f:.]+)\]:(\d+)", value) or re.fullmatch(r"([^:\s]+):(\d+)", value)
    if not m or not _valid_port(m.group(2)):
        raise VpnConfigError(f"The endpoint '{value[:60]}' must look like host:port.")
    _check_host(m.group(1))
    return m.group(1), int(m.group(2))


def parse_wireguard(text: str) -> ParsedConfig:
    warnings: list[str] = []
    interface: dict[str, str] = {}
    peers: list[dict[str, str]] = []
    section: dict[str, str] | None = None
    seen_interface = False
    for raw in text.split("\n"):
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        header = re.fullmatch(r"\[\s*([A-Za-z]+)\s*\]", line)
        if header:
            name = header.group(1).lower()
            if name == "interface":
                if seen_interface:
                    raise VpnConfigError("The config has more than one [Interface] section.")
                seen_interface = True
                section = interface
            elif name == "peer":
                section = {}
                peers.append(section)
            else:
                raise VpnConfigError(f"The section [{header.group(1)}] is not a WireGuard section.")
            continue
        if section is None:
            raise VpnConfigError("This is not a WireGuard config: settings appear before [Interface].")
        if "=" not in line:
            raise VpnConfigError(f"Could not read the line: {line[:80]}")
        key, value = (x.strip() for x in line.split("=", 1))
        lk = key.lower()
        if lk in _WG_HOOKS or lk == "saveconfig":
            warnings.append(f"Removed '{key}': commands never run." if lk in _WG_HOOKS
                            else "Removed 'SaveConfig': the config is never written back.")
            continue
        allowed = _WG_INTERFACE_KEYS if section is interface else _WG_PEER_KEYS
        if lk not in allowed:
            raise VpnConfigError(f"The setting '{key}' is not allowed here.")
        if lk in ("address", "allowedips", "dns") and lk in section:
            section[lk] = section[lk] + ", " + value
        else:
            section[lk] = value
    if not seen_interface:
        raise VpnConfigError("This is not a WireGuard config: it has no [Interface] section.")
    if "privatekey" not in interface:
        raise VpnConfigError("The [Interface] section has no PrivateKey.")
    if "address" not in interface:
        raise VpnConfigError("The [Interface] section has no Address.")
    if not peers:
        raise VpnConfigError("The config has no [Peer] section.")
    _wg_key(interface["privatekey"], "private key")
    addresses = _cidrs(interface["address"], "Address")
    if not addresses:
        raise VpnConfigError("The [Interface] section has no Address.")
    dns: list[str] = []
    for part in (p.strip() for p in interface.get("dns", "").split(",")):
        if not part:
            continue
        try:
            dns.append(str(ipaddress.ip_address(part)))
        except ValueError:
            if not re.fullmatch(r"[A-Za-z0-9.\-]+", part):
                raise VpnConfigError(f"'{part}' in DNS is not an address or search domain.") from None
            dns.append(part)
    for key, rule in (("mtu", r"\d{3,5}"), ("listenport", r"\d{1,5}"), ("fwmark", r"off|0x[0-9A-Fa-f]+|\d+"),
                      ("table", r"off|auto|\d+")):
        if key in interface and not re.fullmatch(rule, interface[key].strip(), flags=re.IGNORECASE):
            raise VpnConfigError(f"The value of {_WG_CANONICAL[key]} is not valid.")
    allowed_ips: list[str] = []
    endpoints: list[tuple[str, int]] = []
    keepalive = False
    for peer in peers:
        if "publickey" not in peer:
            raise VpnConfigError("A [Peer] section has no PublicKey.")
        _wg_key(peer["publickey"], "peer public key")
        if "presharedkey" in peer:
            _wg_key(peer["presharedkey"], "preshared key")
        if "endpoint" not in peer:
            raise VpnConfigError("A [Peer] section has no Endpoint, so there is no server to connect to.")
        endpoints.append(_endpoint(peer["endpoint"]))
        if "allowedips" in peer:
            allowed_ips.extend(str(ipaddress.ip_interface(c).network) for c in _cidrs(peer["allowedips"],
                                                                                       "AllowedIPs"))
        if "persistentkeepalive" in peer:
            if not re.fullmatch(r"off|\d{1,5}", peer["persistentkeepalive"].strip(), flags=re.IGNORECASE):
                raise VpnConfigError("The value of PersistentKeepalive is not valid.")
            keepalive = peer["persistentkeepalive"].strip().lower() != "off"
    out = ["[Interface]"]
    for key in ("privatekey", "address", "mtu", "listenport", "table", "fwmark"):
        if key in interface:
            out.append(f"{_WG_CANONICAL[key]} = {interface[key].strip()}")
    for peer in peers:
        out.append("")
        out.append("[Peer]")
        for key in ("publickey", "presharedkey", "allowedips", "endpoint", "persistentkeepalive"):
            if key in peer:
                out.append(f"{_WG_CANONICAL[key]} = {peer[key].strip()}")
    host, port = endpoints[0]
    summary = {
        "remote_host": host,
        "remote_port": port,
        "protocol": "udp",
        "peers": len(peers),
        "addresses": addresses,
        "allowed_ips": allowed_ips,
        "dns": dns,
        "has_preshared_key": any("presharedkey" in p for p in peers),
        "keepalive": keepalive,
        "full_tunnel": any(c in ("0.0.0.0/0", "::/0") for c in allowed_ips),
        "warnings": warnings,
    }
    return ParsedConfig(kind=WIREGUARD, config="\n".join(out) + "\n", summary=summary, warnings=warnings)


def wireguard_dns(summary: dict | None) -> list[str]:
    return list((summary or {}).get("dns") or [])
