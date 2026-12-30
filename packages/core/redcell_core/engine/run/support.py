from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import quote

from sqlalchemy.exc import DBAPIError

from ...config import settings
from ...cvss import rate

OUTPUT_HEAD = 2400
OUTPUT_TAIL = 1600
OUTPUT_MAX = OUTPUT_HEAD + OUTPUT_TAIL

_REMOTE_LISTENER_PY = (
    "import socket,sys,os,threading\n"
    "p=int(sys.argv[1])\n"
    "s=socket.socket()\n"
    "s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)\n"
    "s.bind(('0.0.0.0',p))\n"
    "s.listen(1)\n"
    "sys.stderr.write('LISTENING %d\\n'%p);sys.stderr.flush()\n"
    "c,a=s.accept()\n"
    "sys.stderr.write('CONNECT %s:%d\\n'%(a[0],a[1]));sys.stderr.flush()\n"
    "def _pin():\n"
    "    while True:\n"
    "        d=os.read(0,4096)\n"
    "        if not d:break\n"
    "        try:c.sendall(d)\n"
    "        except Exception:break\n"
    "threading.Thread(target=_pin,daemon=True).start()\n"
    "while True:\n"
    "    d=c.recv(4096)\n"
    "    if not d:break\n"
    "    os.write(1,d)\n"
)


def clip_output(text: str) -> tuple[str, int]:
    if len(text) <= OUTPUT_MAX:
        return text, 0
    head, tail = text[:OUTPUT_HEAD], text[-OUTPUT_TAIL:]
    head_end, tail_start = head.rfind("\n"), tail.find("\n")
    if head_end > OUTPUT_HEAD // 2:
        head = head[:head_end]
    if 0 <= tail_start < OUTPUT_TAIL // 2:
        tail = tail[tail_start + 1:]
    omitted = len(text) - len(head) - len(tail)
    return f"{head}\n[... {omitted} characters omitted ...]\n{tail}", omitted


def summarize_progress(findings, hosts, loot) -> str | None:
    live = [f for f in findings if getattr(f, "status", "") != "dismissed"]
    if not (live or hosts or loot):
        return None
    lines: list[str] = []
    if live:
        lines.append("Findings already recorded (do not record these again; to add to one, call record_finding "
                     "with its id):")
        for f in live[:40]:
            loc = f" @ {f.location}" if getattr(f, "location", "") else ""
            fid = getattr(f, "id", "")
            lead = f"{fid} " if fid else ""
            lines.append(f"- {lead}[{f.severity}] {f.title}{loc} (status: {f.status})")
    if hosts:
        lines.append("Attack surface already mapped:")
        for h in hosts[:40]:
            ip = f" ({h.ip})" if getattr(h, "ip", None) else ""
            ports = [p.get("port", p) if isinstance(p, dict) else p for p in (h.ports or [])][:12]
            pstr = f" ports {', '.join(str(p) for p in ports)}" if ports else ""
            tech = f" tech {', '.join(str(t) for t in (h.tech or [])[:8])}" if h.tech else ""
            lines.append(f"- {h.host}{ip}{pstr}{tech}")
    if loot:
        lines.append("Loot and credentials already collected:")
        for x in loot[:30]:
            lines.append(f"- {x.kind}: {x.label}")
    return "\n".join(lines)


def resolve_cvss(args: dict[str, Any]) -> float:
    return rate(args.get("severity"), args.get("cvss"), args.get("cvss_vector")).cvss


def is_source_url(source: str) -> bool:
    s = source.strip().lower()
    return "://" in s or s.startswith("git@")


class SourceError(RuntimeError):
    pass


_BARE_URL_RE = re.compile(r"^[a-z0-9-]+\.[a-z0-9.-]+(?::\d+)?/\S+$", re.I)
_FOLDER_RE = re.compile(r"^(?:/|[a-z]:[\\/])[^:\n]*$", re.I)
_URL_LOGIN_RE = re.compile(r"(?<=://)(?:[^/?#\s]*:\S*@|[^/?#\s]*@)")


def normalize_source(source: str | None) -> str:
    """The source as it is used: a repository address typed without a scheme gets https."""
    text = (source or "").strip()
    return f"https://{text}" if _BARE_URL_RE.match(text) else text


def source_problem(source: str | None) -> str | None:
    """Why a code review cannot use this source, or None when it can be tried."""
    text = normalize_source(source)
    if not text:
        return "Add the repository URL or folder to review."
    if is_source_url(text):
        if re.search(r"\s", text) or not safe_source(text):
            return "The repository URL contains a space or a character that is not allowed in it."
        return None
    if not _FOLDER_RE.match(text):
        return "The source must be a repository URL or the full path of a folder."
    return None


def hide_url_login(text: str) -> str:
    return _URL_LOGIN_RE.sub("", text)


def safe_source(source: str) -> bool:
    return not any(c in source for c in ("'", '"', ";", "|", "&", "`", "$", "\n", "\\", "<", ">", "("))


def in_callback_range(port: int) -> bool:
    return settings.callback_port_min <= port <= settings.callback_port_max


def proxy_url_with_creds(proxy, secret: str | None) -> str:
    url = (proxy.url or "").strip()
    if "://" not in url:
        scheme = "socks5" if getattr(proxy, "kind", "") == "socks5" else "http"
        url = f"{scheme}://{url}"
    user = getattr(proxy, "username", None)
    if user and secret and "@" not in url.split("://", 1)[1]:
        scheme, rest = url.split("://", 1)
        return scheme + "://" + quote(user, safe="") + ":" + quote(secret, safe="") + "@" + rest
    return url


_BAD_CALL_ERRORS = (TypeError, ValueError, LookupError, AttributeError, ArithmeticError)
_BAD_VALUE_SQLSTATES = ("22", "23")
_FAILURE_TEXT_MAX = 300


def parse_tool_args(raw: Any) -> tuple[dict[str, Any], str | None]:
    if isinstance(raw, dict):
        return raw, None
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return {}, None
    try:
        args = json.loads(raw)
    except (TypeError, ValueError, RecursionError) as exc:
        return {}, f"its arguments are not valid JSON ({exc}); they may have been cut off"
    if args is None:
        return {}, None
    if not isinstance(args, dict):
        return {}, "its arguments must be a JSON object with named fields"
    return args, None


def not_run_result(name: str, problem: str) -> dict[str, Any]:
    return {"error": f"{name} was not run: {problem}. Send the call again with complete arguments."}


def bad_call_result(name: str, exc: Exception) -> dict[str, Any] | None:
    if isinstance(exc, DBAPIError):
        if not str(getattr(exc.orig, "sqlstate", None) or "").startswith(_BAD_VALUE_SQLSTATES):
            return None
        detail = str(exc.orig).split(": ", 1)[-1]
    elif isinstance(exc, _BAD_CALL_ERRORS):
        detail = f"{type(exc).__name__}: {exc}"
    else:
        return None
    return {"error": f"{name} failed: {detail[:_FAILURE_TEXT_MAX]}. Check the arguments and try again."}
