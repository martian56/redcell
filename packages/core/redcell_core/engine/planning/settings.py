"""Session settings during planning: what the planner may propose, what the operator may change, and
what must hold before a run can start. Shared by the planner's propose_settings tool and the session
PATCH route so both refuse the same things for the same reasons."""

from __future__ import annotations

import asyncio
import ipaddress
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx
from cryptography.fernet import InvalidToken
from sqlalchemy.ext.asyncio import AsyncSession

from ... import model_ids
from ...repositories import files as files_repo
from ...repositories import provider_credentials as creds_repo
from ...repositories import providers as providers_repo
from ...repositories import proxies as proxies_repo
from ...repositories import servers as servers_repo
from ...repositories import session_servers as session_servers_repo
from ...repositories import sessions as sessions_repo
from ...repositories import settings as settings_repo
from ...repositories import vpn_profiles as vpn_repo
from ...schemas import LlmSettings
from .. import scope
from ..llm import KEYLESS_PROVIDERS, OLLAMA_URL, resolve_provider_credentials
from ..run.support import source_problem as code_source_problem
from ..source_folder import source_problem

PROBE_SECONDS = 3.0
KINDS = ("general", "network", "osint", "code", "mobile")
NOISE = ("quiet", "balanced", "aggressive")
INTERCEPTION = ("autonomous", "supervised", "rules")
EXTRA_ROLES = ("pivot", "mobile")
FIELDS = ("name", "client", "kind", "source", "scope", "targets", "exclusions", "server_id", "proxy_id",
          "vpn_profile_id", "servers", "provider", "model", "noise_profile", "interception_mode", "roe", "brief")
CAMEL = {"server_id": "serverId", "proxy_id": "proxyId", "vpn_profile_id": "vpnProfileId",
         "noise_profile": "noiseProfile", "interception_mode": "interceptionMode"}
PROXY_OR_VPN = ("Choose either an egress proxy or a VPN, not both. A VPN already carries the session's traffic, "
                "so a proxy on top of it would not be used.")
PLACEHOLDERS = {"not set", "none", "n/a", "unknown"}
_TEXT_LIMITS = {"name": 120, "client": 120, "source": 2000, "roe": 8000, "brief": 8000}
_HOSTLIKE = re.compile(r"^(?:\*\.)?(?:[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9])?\.)*[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
                       r"(?::\d{1,5})?$", re.I)


@dataclass
class Catalog:
    servers: dict[str, dict[str, Any]] = field(default_factory=dict)
    proxies: dict[str, str] = field(default_factory=dict)
    vpns: dict[str, dict[str, Any]] = field(default_factory=dict)
    models: list[tuple[str, str]] = field(default_factory=list)
    default_model: tuple[str, str] = ("", "")
    providers: set[str] = field(default_factory=set)
    keyless: dict[str, str] = field(default_factory=dict)
    not_set_up: frozenset[str] = frozenset()

    def set_up_models(self) -> list[tuple[str, str]]:
        """Models the planner may suggest: a provider without a key counts only once its endpoint is set."""
        return [(p, m) for p, m in self.models if p not in self.not_set_up]


def keyless_endpoint(provider: Any, stored_key: str, stored_base: str | None, base: LlmSettings) -> str | None:
    """The endpoint a run would use for a provider that works without an API key, or None when it uses a key."""
    api_key, api_base = resolve_provider_credentials(
        provider.id, stored_key, stored_base, base, inherit_same_provider_base=True)
    if provider.needs_key and api_key:
        return None
    return api_base or (OLLAMA_URL if provider.id == "ollama" else None)


async def load_catalog(s: AsyncSession) -> Catalog:
    cfg = await settings_repo.get(s)
    base = LlmSettings(**cfg.llm) if cfg.llm else LlmSettings()
    keyless: dict[str, str] = {}
    not_set_up: set[str] = set()
    for p in await providers_repo.list_all(s):
        if p.needs_key and p.id not in KEYLESS_PROVIDERS:
            continue
        try:
            key, saved = await creds_repo.get_secret(s, p.id)
        except InvalidToken:
            key, saved = "", await creds_repo.get_api_base(s, p.id)
        if not saved and p.id != base.provider:
            not_set_up.add(p.id)
        endpoint = keyless_endpoint(p, key, saved, base)
        if endpoint:
            keyless[p.id] = endpoint
    return Catalog(
        servers={r.id: {"name": r.name, "status": r.status, "vpn_ready": r.vpn_ready}
                 for r in await servers_repo.list_all(s)},
        proxies={r.id: r.label for r in await proxies_repo.list_all(s)},
        vpns={r.id: {"name": r.name, "kind": r.kind} for r in await vpn_repo.list_all(s)},
        models=[(p, m) for p, _, m in await providers_repo.available(s)],
        default_model=(base.provider, base.model),
        providers=await providers_repo.ready_ids(s),
        keyless=keyless,
        not_set_up=frozenset(not_set_up),
    )


def _origin(url: str) -> str:
    """The endpoint without a login, path or query, which can hold secrets."""
    try:
        parts = urlsplit(url)
        host = f"[{parts.hostname}]" if ":" in (parts.hostname or "") else parts.hostname
        port = f":{parts.port}" if parts.port else ""
    except ValueError:
        host = None
    return f"{parts.scheme}://{host}{port}" if host else "that is saved for it"


def _effective_model(values: dict[str, Any], catalog: Catalog) -> tuple[str, str]:
    return (values.get("provider") or "", values["model"]) if values.get("model") else catalog.default_model


async def endpoint_error(clean: dict[str, Any], current: dict[str, Any], catalog: Catalog) -> str | None:
    """Why a newly picked model that needs no API key cannot be used, or None when its endpoint answers."""
    if "model" not in clean:
        return None
    provider, model = _effective_model(clean, catalog)
    if provider not in catalog.keyless or provider == _effective_model(current, catalog)[0]:
        return None
    url = catalog.keyless[provider]
    try:
        async with asyncio.timeout(PROBE_SECONDS), httpx.AsyncClient() as client, client.stream("GET", url):
            return None
    except (httpx.HTTPError, httpx.InvalidURL, TimeoutError):
        return (f"The model {provider}/{model} cannot be used: nothing answers at the {provider} endpoint "
                f"{_origin(url)}. Leave provider and model out to keep the current model.")


async def snapshot(s: AsyncSession, session) -> dict[str, Any]:
    attached = await session_servers_repo.list_for_session(s, session.id)
    extra = [{"server_id": a.server_id, "role": a.role} for a in attached if a.role in EXTRA_ROLES]
    return {
        "name": session.name or "", "client": session.client or "", "kind": session.kind or "general",
        "source": session.source or "", "scope": list(session.scope or []), "targets": list(session.targets or []),
        "exclusions": list(getattr(session, "exclusions", None) or []),
        "server_id": session.server_id or "", "proxy_id": session.proxy_id or "",
        "vpn_profile_id": session.vpn_profile_id or "", "servers": extra,
        "provider": session.provider or "", "model": session.model or "",
        "noise_profile": session.noise_profile or "balanced",
        "interception_mode": session.interception_mode or "autonomous",
        "roe": session.roe or "", "brief": session.brief or "",
    }


def camel_values(snap: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in snap.items():
        if key == "servers":
            value = [{"serverId": x["server_id"], "role": x["role"]} for x in value]
        out[CAMEL.get(key, key)] = value
    return out


def changed_fields(before: dict[str, Any] | None, after: dict[str, Any]) -> list[str]:
    if before is None:
        return []
    return [k for k in FIELDS if before.get(k) != after.get(k)]


def _entries(value: Any, field_name: str, errors: list[str]) -> list[str] | None:
    if isinstance(value, str):
        value = [x for x in re.split(r"[\n,]", value)]
    if not isinstance(value, list):
        errors.append(f"{field_name} must be a list of strings.")
        return None
    out: list[str] = []
    for item in value:
        if not isinstance(item, str):
            errors.append(f"{field_name} must be a list of strings.")
            return None
        item = item.strip()
        if not item:
            continue
        if len(item) > 500:
            errors.append(f"A {field_name} entry is longer than 500 characters.")
            return None
        if item not in out:
            out.append(item)
    if len(out) > 200:
        errors.append(f"{field_name} can hold at most 200 entries.")
        return None
    return out


def placeholder_errors(changes: dict[str, Any]) -> list[str]:
    """Refuse text the planner uses to mean "nothing here" in place of an empty value."""
    errors: list[str] = []
    for key in (*_TEXT_LIMITS, "scope", "targets", "exclusions"):
        value = changes.get(key)
        if isinstance(value, str):
            items = re.split(r"[\n,]", value) if key in ("scope", "targets", "exclusions") else [value]
        else:
            items = value if isinstance(value, list) else []
        bad = next((x.strip() for x in items if isinstance(x, str) and x.strip().lower() in PLACEHOLDERS), None)
        if bad:
            clear = "" if key == "name" else ", or send an empty value to clear it"
            errors.append(f"{key} is set to the placeholder {bad!r}. Leave the field out if there is no value yet"
                          f"{clear}.")
    return errors


def _looks_like_target(item: str) -> bool:
    if "://" in item:
        return re.match(r"^https?://[^\s/]+", item, re.I) is not None
    if "/" in item:
        try:
            ipaddress.ip_network(item, strict=False)
            return True
        except ValueError:
            return False
    if item.startswith("["):
        inner, sep, rest = item[1:].partition("]")
        if sep and (not rest or re.fullmatch(r":\d{1,5}", rest)):
            try:
                ipaddress.IPv6Address(inner)
                return True
            except ValueError:
                return False
        return False
    try:
        ipaddress.ip_address(item)
        return True
    except ValueError:
        return bool(_HOSTLIKE.match(item))


def exclusion_problem(entries: list[str]) -> str | None:
    """Why some exclusions could not be enforced, or None. Saving one anyway would show a limit nothing keeps."""
    bad = [e for e in entries if not scope.can_exclude(e)]
    if not bad:
        return None
    return (f"These exclusions are not a host, wildcard, IP, range, CIDR or URL: {', '.join(bad[:5])}. "
            "Put other limits in the rules of engagement.")


def _match_model(provider: str, model: str, catalog: Catalog) -> tuple[str, str] | None:
    if provider:
        return (provider, model) if provider in catalog.providers else None
    hits = [pm for pm in catalog.models if pm[1] == model]
    if len(hits) == 1:
        return hits[0]
    if "/" in model:
        head, _, tail = model.partition("/")
        if (head, tail) in catalog.models or (not hits and tail and head in catalog.providers):
            return (head, tail)
    return hits[0] if hits else None


def validate(changes: dict[str, Any], current: dict[str, Any], catalog: Catalog) -> tuple[dict[str, Any], list[str]]:
    """Check proposed changes against the current settings and what exists. Returns the normalized
    changes and every reason something was refused; nothing is applied when there are reasons."""
    errors: list[str] = []
    clean: dict[str, Any] = {}
    for key in changes:
        if key not in FIELDS:
            errors.append(f"Unknown setting {key}.")
    wrong_type = [key for key in ("server_id", "proxy_id", "vpn_profile_id", "provider", "model")
                  if changes.get(key) is not None and not isinstance(changes[key], str)]
    if wrong_type:
        return {}, errors + [f"{key} must be text." for key in wrong_type]
    for key, limit in _TEXT_LIMITS.items():
        if key not in changes:
            continue
        value = changes[key]
        if value is None:
            value = ""
        if not isinstance(value, str):
            errors.append(f"{key} must be text.")
            continue
        value = value.strip()
        if len(value) > limit:
            errors.append(f"{key} is longer than {limit} characters.")
            continue
        if key == "name" and not value:
            errors.append("The session needs a name.")
            continue
        clean[key] = value
    if "kind" in changes:
        if changes["kind"] in KINDS:
            clean["kind"] = changes["kind"]
        else:
            errors.append(f"Type must be one of {', '.join(KINDS)}, not {changes['kind']!r}.")
    kind = clean.get("kind", current.get("kind") or "general")
    if ("source" in clean or "kind" in clean) and (
            bad_source := source_problem(kind, clean.get("source", current.get("source")))):
        errors.append(bad_source)
    for key in ("scope", "targets", "exclusions"):
        if key in changes:
            entries = _entries(changes[key], key, errors)
            if entries is None:
                continue
            if key == "exclusions":
                if problem := exclusion_problem(entries):
                    errors.append(problem)
                    continue
            elif kind == "network":
                bad = [e for e in entries if not _looks_like_target(e)]
                if bad:
                    errors.append(f"These {key} entries are not a domain, wildcard, IP, CIDR or URL: "
                                  f"{', '.join(bad[:5])}.")
                    continue
            clean[key] = entries
    for key, allowed in (("noise_profile", NOISE), ("interception_mode", INTERCEPTION)):
        if key in changes:
            if changes[key] in allowed:
                clean[key] = changes[key]
            else:
                errors.append(f"{key} must be one of {', '.join(allowed)}.")
    if "server_id" in changes:
        sid = changes["server_id"] or ""
        if sid and sid not in catalog.servers:
            errors.append(f"There is no execution server with id {sid}. Use one of the listed servers, or an "
                          "empty value to run on this host.")
        elif sid and catalog.servers[sid].get("status") == "error":
            errors.append(f"The server {catalog.servers[sid]['name']} failed its last connection test. Test it on "
                          "the Servers page or pick another.")
        else:
            clean["server_id"] = sid
    if "proxy_id" in changes:
        pid = changes["proxy_id"] or ""
        if pid and pid not in catalog.proxies:
            errors.append(f"There is no proxy with id {pid}.")
        else:
            clean["proxy_id"] = pid
    if "vpn_profile_id" in changes:
        vid = changes["vpn_profile_id"] or ""
        if vid and vid not in catalog.vpns:
            errors.append(f"There is no VPN profile with id {vid}.")
        else:
            clean["vpn_profile_id"] = vid
    proxy = clean.get("proxy_id", current.get("proxy_id") or "")
    vpn = clean.get("vpn_profile_id", current.get("vpn_profile_id") or "")
    if proxy and vpn:
        errors.append(PROXY_OR_VPN + " Set the other one to an empty value.")
    if vpn and kind == "mobile":
        errors.append("A VPN is not available for mobile sessions.")
    execution = clean.get("server_id", current.get("server_id") or "")
    if "servers" in changes:
        raw = [] if changes["servers"] is None else changes["servers"]
        extra: list[dict[str, str]] = []
        if not isinstance(raw, list):
            errors.append("Additional hosts must be a list.")
        else:
            for item in raw:
                if not isinstance(item, dict):
                    errors.append("Each additional host needs a server id and a role.")
                    break
                sid = item.get("server_id") or item.get("serverId") or ""
                role = item.get("role") or "pivot"
                if sid not in catalog.servers:
                    errors.append(f"There is no server with id {sid} to add as a host.")
                elif role not in EXTRA_ROLES:
                    errors.append(f"An additional host is a pivot or a mobile device, not {role}.")
                elif sid == execution:
                    errors.append(f"{catalog.servers[sid]['name']} is already the execution server.")
                elif not any(x["server_id"] == sid and x["role"] == role for x in extra):
                    extra.append({"server_id": sid, "role": role})
            if sum(1 for x in extra if x["role"] == "mobile") > 1:
                errors.append("Only one mobile device host can be attached.")
            clean["servers"] = extra
    if "model" in changes or "provider" in changes:
        model = (changes.get("model") or "").strip()
        provider = (changes.get("provider") or "").strip()
        if not model:
            clean["model"] = ""
            clean["provider"] = ""
        else:
            hit = _match_model(provider, model, catalog)
            if bad := model_ids.problem(hit[1] if hit else model):
                errors.append(bad)
            elif hit is None:
                sample = ", ".join(f"{p}/{m}" for p, m in catalog.set_up_models()[:8]) or "none"
                errors.append(f"The model {provider + '/' if provider else ''}{model} is not available. Only "
                              f"models with an API key can be used, for example: {sample}. For a model that is not "
                              "listed, name its provider too.")
            else:
                clean["provider"], clean["model"] = hit
    return ({} if errors else clean), errors


async def apply(s: AsyncSession, session_id: str, clean: dict[str, Any]) -> None:
    columns: dict[str, Any] = {}
    for key, value in clean.items():
        if key == "servers":
            continue
        if key in ("source", "roe", "brief", "server_id", "proxy_id", "vpn_profile_id", "provider", "model"):
            value = value or None
        columns[key] = value
    if columns:
        await sessions_repo.update(s, session_id, columns)
    if "server_id" in clean:
        current = await session_servers_repo.get_by_role(s, session_id, "execution")
        if clean["server_id"]:
            await session_servers_repo.attach(s, session_id, clean["server_id"], "execution")
        elif current is not None:
            await session_servers_repo.detach(s, session_id, current.server_id, "execution")
    if "servers" in clean:
        wanted = {(x["server_id"], x["role"]) for x in clean["servers"]}
        for row in await session_servers_repo.list_for_session(s, session_id):
            if row.role in EXTRA_ROLES and (row.server_id, row.role) not in wanted:
                await session_servers_repo.detach(s, session_id, row.server_id, row.role)
        for sid, role in sorted(wanted):
            await session_servers_repo.attach(s, session_id, sid, role)


def start_problems(snap: dict[str, Any], catalog: Catalog, *, has_app_file: bool) -> list[str]:
    problems: list[str] = []
    kind = snap.get("kind") or "general"
    if not (snap.get("name") or "").strip():
        problems.append("Give the session a name.")
    if kind in ("network", "general"):
        if not snap.get("scope"):
            problems.append("Add at least one scope entry, so the run knows where it may go.")
        if not snap.get("targets"):
            problems.append("Add at least one target.")
    elif kind == "osint" and not (snap.get("scope") or snap.get("targets")):
        problems.append("Add the subject of the investigation as a target.")
    elif kind == "code" and (problem := code_source_problem(snap.get("source"))):
        problems.append(problem)
    elif bad_source := source_problem(kind, snap.get("source")):
        problems.append(bad_source)
    elif kind == "mobile" and not has_app_file:
        problems.append("Upload the app binary (APK, AAB or IPA) first.")
    server = snap.get("server_id") or ""
    if server and server not in catalog.servers:
        problems.append("The execution server no longer exists. Pick another one or run on this host.")
    elif server and catalog.servers[server].get("status") == "error":
        problems.append(f"The server {catalog.servers[server]['name']} failed its last connection test.")
    if snap.get("proxy_id") and snap.get("vpn_profile_id"):
        problems.append(PROXY_OR_VPN)
    if snap.get("proxy_id") and snap["proxy_id"] not in catalog.proxies:
        problems.append("The egress proxy no longer exists.")
    if snap.get("vpn_profile_id"):
        if snap["vpn_profile_id"] not in catalog.vpns:
            problems.append("The VPN profile no longer exists.")
        elif kind == "mobile":
            problems.append("A VPN is not available for mobile sessions.")
    model = (snap.get("provider") or "", snap.get("model") or "")
    if model[1]:
        if model[0] not in catalog.providers:
            problems.append(f"The model {model[1]} has no API key. Add one in Settings or pick another model.")
    elif catalog.default_model[0] not in catalog.providers:
        problems.append(f"The default model {catalog.default_model[1]} has no API key. Add one in Settings or "
                        "pick a model.")
    return problems


async def has_app_file(s: AsyncSession, session_id: str) -> bool:
    return bool(await files_repo.list_for_session(s, session_id, kind="assessment"))
