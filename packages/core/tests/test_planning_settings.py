"""Settings proposed by the planner or changed by the operator are checked the same way."""

import asyncio
import time
from contextlib import asynccontextmanager
from dataclasses import replace
from types import SimpleNamespace

import pytest
from redcell_core.engine.planning import prompt
from redcell_core.engine.planning import settings as draft
from redcell_core.engine.planning.gate import Budget, Named
from redcell_core.engine.planning.settings import Catalog, placeholder_errors, start_problems, validate
from redcell_core.schemas import LlmSettings

CAT = Catalog(
    servers={"srv-1": {"name": "edge", "status": "connected", "vpn_ready": True},
             "srv-2": {"name": "broken", "status": "error", "vpn_ready": None},
             "srv-3": {"name": "pivot", "status": "unchecked", "vpn_ready": None}},
    proxies={"prx-1": "Tor"},
    vpns={"vpn-1": {"name": "htb", "kind": "openvpn"}},
    models=[("moonshot", "kimi-k3"), ("anthropic", "claude-opus-5-5")],
    default_model=("moonshot", "kimi-k3"),
    providers={"moonshot", "anthropic", "custom"},
)

BASE = {"name": "Acme", "client": "", "kind": "network", "source": "", "scope": ["acme.com"],
        "targets": ["https://acme.com"], "exclusions": [], "server_id": "", "proxy_id": "", "vpn_profile_id": "",
        "servers": [], "provider": "", "model": "", "noise_profile": "balanced", "interception_mode": "autonomous",
        "roe": "", "brief": ""}


def test_valid_changes_are_normalized():
    clean, errors = validate({"name": "  HTB Box ", "scope": "10.10.11.0/24\n10.10.11.5", "targets": ["10.10.11.5"],
                              "vpn_profile_id": "vpn-1", "model": "claude-opus-5-5", "noise_profile": "aggressive",
                              "servers": [{"server_id": "srv-3", "role": "pivot"}]}, BASE, CAT)
    assert errors == []
    assert clean["name"] == "HTB Box" and clean["scope"] == ["10.10.11.0/24", "10.10.11.5"]
    assert (clean["provider"], clean["model"]) == ("anthropic", "claude-opus-5-5")
    assert clean["servers"] == [{"server_id": "srv-3", "role": "pivot"}]


def test_unknown_and_invalid_values_are_refused_with_reasons():
    clean, errors = validate({"color": "red", "kind": "web", "noise_profile": "loud", "server_id": "srv-9",
                              "proxy_id": "prx-9", "vpn_profile_id": "vpn-9", "model": "gpt-99",
                              "interception_mode": "manual", "name": ""}, BASE, CAT)
    assert clean == {}
    text = " ".join(errors)
    for needle in ("Unknown setting color", "Type must be one of", "noise_profile", "no execution server",
                   "no proxy", "no VPN profile", "gpt-99 is not available", "interception_mode", "needs a name"):
        assert needle in text, needle


@pytest.mark.parametrize("value", [0, False, [], {}, 1, ["srv-1"]])
@pytest.mark.parametrize("key", ["server_id", "proxy_id", "vpn_profile_id", "provider", "model"])
def test_values_that_are_not_text_are_refused(key, value):
    clean, errors = validate({key: value}, {**BASE, "server_id": "srv-1"}, CAT)
    assert clean == {}
    assert errors == [f"{key} must be text."]


@pytest.mark.parametrize("value", [None, ""])
def test_an_empty_value_still_clears_the_execution_server(value):
    assert validate({"server_id": value}, {**BASE, "server_id": "srv-1"}, CAT) == ({"server_id": ""}, [])


@pytest.mark.parametrize("value", [0, False, "", {}])
def test_additional_hosts_must_be_a_list(value):
    assert validate({"servers": value}, BASE, CAT) == ({}, ["Additional hosts must be a list."])


def test_a_failed_server_and_bad_hosts_are_refused():
    _, errors = validate({"server_id": "srv-2"}, BASE, CAT)
    assert "failed its last connection test" in errors[0]
    _, errors = validate({"servers": [{"server_id": "srv-1", "role": "execution"}]}, BASE, CAT)
    assert "pivot or a mobile device" in errors[0]
    _, errors = validate({"server_id": "srv-1", "servers": [{"server_id": "srv-1", "role": "pivot"}]}, BASE, CAT)
    assert "already the execution server" in errors[0]
    _, errors = validate({"targets": ["not a host!", "https://ok.acme.com"]}, BASE, CAT)
    assert "not a domain" in errors[0]


def test_free_text_targets_are_fine_outside_network_sessions():
    clean, errors = validate({"kind": "osint", "targets": ["Jane Doe", "@janedoe"]}, BASE, CAT)
    assert errors == [] and clean["targets"] == ["Jane Doe", "@janedoe"]


def test_proxy_and_vpn_exclude_each_other():
    _, errors = validate({"proxy_id": "prx-1", "vpn_profile_id": "vpn-1"}, BASE, CAT)
    assert errors[0].startswith("Choose either an egress proxy or a VPN")
    _, errors = validate({"vpn_profile_id": "vpn-1"}, {**BASE, "proxy_id": "prx-1"}, CAT)
    assert errors[0].startswith("Choose either")
    clean, errors = validate({"vpn_profile_id": "vpn-1", "proxy_id": ""}, {**BASE, "proxy_id": "prx-1"}, CAT)
    assert errors == [] and clean["proxy_id"] == "" and clean["vpn_profile_id"] == "vpn-1"
    _, errors = validate({"kind": "mobile", "vpn_profile_id": "vpn-1"}, BASE, CAT)
    assert "mobile" in errors[0]


def test_start_needs_scope_targets_and_usable_settings():
    assert start_problems(BASE, CAT, has_app_file=False) == []
    problems = start_problems({**BASE, "scope": [], "targets": []}, CAT, has_app_file=False)
    assert len(problems) == 2 and "scope" in problems[0] and "target" in problems[1]
    assert "repository" in start_problems({**BASE, "kind": "code"}, CAT, has_app_file=False)[0]
    assert "app binary" in start_problems({**BASE, "kind": "mobile"}, CAT, has_app_file=False)[0]
    assert start_problems({**BASE, "kind": "mobile"}, CAT, has_app_file=True) == []
    assert "Choose either" in start_problems({**BASE, "proxy_id": "prx-1", "vpn_profile_id": "vpn-1"}, CAT,
                                             has_app_file=False)[0]
    assert "failed" in start_problems({**BASE, "server_id": "srv-2"}, CAT, has_app_file=False)[0]
    no_keys = Catalog(default_model=("moonshot", "kimi-k3"))
    assert "no API key" in start_problems(BASE, no_keys, has_app_file=False)[0]


@pytest.mark.parametrize("source", ["https://github.com/acme/app", "github.com/acme/app", "git@github.com:acme/app.git",
                                    "/srv/app (old)", "C:\\code\\app", "C:/code/app"])
def test_a_usable_source_can_start(source):
    assert start_problems({**BASE, "kind": "code", "source": source}, CAT, has_app_file=False) == []


@pytest.mark.parametrize("source", ["  ", "app", "./app", "~/app", "https://github.com/acme/app; id",
                                    "https://github.com/acme/my app", "/srv/app:/etc"])
def test_an_unusable_source_is_named_before_the_start(source):
    assert len(start_problems({**BASE, "kind": "code", "source": source}, CAT, has_app_file=False)) == 1


def test_card_values_are_camel_case_and_changes_are_listed():
    after = {**BASE, "targets": ["https://acme.com", "https://api.acme.com"], "vpn_profile_id": "vpn-1"}
    assert draft.changed_fields(BASE, after) == ["targets", "vpn_profile_id"]
    values = draft.camel_values({**after, "servers": [{"server_id": "srv-3", "role": "pivot"}]})
    assert values["vpnProfileId"] == "vpn-1" and values["servers"] == [{"serverId": "srv-3", "role": "pivot"}]


def test_planner_prompt_asks_for_a_single_objective_in_the_brief_and_a_target_first():
    assert "start the brief with that objective" in prompt.SYSTEM
    assert "do not call request_start" in prompt.SYSTEM
    assert "\u2014" not in prompt.SYSTEM and "\u2013" not in prompt.SYSTEM


@pytest.mark.parametrize("value", ["not set", "Not Set", " none ", "N/A", "unknown"])
def test_placeholder_text_is_not_a_setting(value):
    for key in ("name", "client", "source", "roe", "brief"):
        errors = placeholder_errors({key: value})
        assert len(errors) == 1 and errors[0].startswith(f"{key} is set to the placeholder"), key
        assert ("send an empty value" in errors[0]) == (key != "name"), key
    for key in ("scope", "targets"):
        assert len(placeholder_errors({key: ["acme.com", value]})) == 1, key
        assert len(placeholder_errors({key: f"acme.com, {value}"})) == 1, key


def test_real_and_empty_values_are_not_placeholders():
    assert placeholder_errors({"name": "Unknown Worlds review", "client": "", "source": None, "scope": [],
                               "targets": ["none.example.com"], "roe": "None of the staging hosts.",
                               "vpn_profile_id": "none"}) == []


LOCAL = Catalog(models=[("ollama", "qwen3"), *CAT.models], default_model=("moonshot", "kimi-k3"),
                keyless={"ollama": "http://localhost:11434"}, not_set_up=frozenset({"ollama"}))


def test_a_local_provider_without_an_endpoint_is_not_offered_to_the_planner():
    text = prompt.context(BASE, LOCAL, Named(), Budget(5), files=[], confirm_pending=False)
    assert "- moonshot/kimi-k3" in text and "ollama" not in text
    _, errors = validate({"model": "gpt-99"}, BASE, LOCAL)
    assert "ollama" not in errors[0]
    ready = replace(LOCAL, not_set_up=frozenset())
    assert "- ollama/qwen3" in prompt.context(BASE, ready, Named(), Budget(5), files=[], confirm_pending=False)


@pytest.mark.parametrize("provider,needs_key,stored,expected", [
    ("custom", True, ("", "http://gpu:8080/v1"), "http://gpu:8080/v1"),
    ("custom", True, ("sk-saved", "http://gpu:8080/v1"), None),
    ("custom", True, ("", None), None),
    ("ollama", False, ("", None), "http://localhost:11434"),
])
def test_the_endpoint_of_a_provider_used_without_a_key(provider, needs_key, stored, expected):
    row = SimpleNamespace(id=provider, needs_key=needs_key)
    base = LlmSettings(provider="openrouter", model="m", api_key="sk-default")
    assert draft.keyless_endpoint(row, *stored, base) == expected


NOTHING_THERE = "http://127.0.0.1:9"


async def test_going_back_to_a_default_nothing_serves_is_refused():
    cat = replace(CAT, default_model=("ollama", "qwen3"), keyless={"ollama": NOTHING_THERE})
    current = {**BASE, "provider": "moonshot", "model": "kimi-k3"}
    clean, errors = validate({"model": ""}, current, cat)
    assert errors == []
    assert "ollama/qwen3 cannot be used" in await draft.endpoint_error(clean, current, cat)
    assert await draft.endpoint_error(clean, BASE, cat) is None
    assert await draft.endpoint_error({"name": "Acme"}, current, cat) is None


@asynccontextmanager
async def _trickling(head):
    async def answer(reader, writer):
        try:
            writer.write(head)
            while True:
                writer.write(b"x")
                await writer.drain()
                await asyncio.sleep(0.05)
        except ConnectionError:
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(answer, "127.0.0.1", 0)
    try:
        yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
    finally:
        server.close()


@pytest.mark.parametrize("head,limit,refused", [
    (b"HTTP/1.1 200 OK\r\nX-Slow: ", 0.5, True),
    (b"HTTP/1.1 200 OK\r\nContent-Length: 1000000\r\n\r\n", 5.0, False),
])
async def test_a_trickling_endpoint_does_not_hold_the_planner(monkeypatch, head, limit, refused):
    monkeypatch.setattr(draft, "PROBE_SECONDS", limit)
    async with _trickling(head) as url:
        started = time.monotonic()
        error = await asyncio.wait_for(
            draft.endpoint_error({"provider": "ollama", "model": "qwen3"}, BASE,
                                 replace(CAT, keyless={"ollama": url})), 10)
    assert bool(error) is refused
    assert time.monotonic() - started < 4


def test_the_planner_is_told_to_leave_the_model_alone():
    assert "Leave provider and model out of propose_settings" in prompt.SYSTEM


def test_empty_settings_are_shown_without_a_value_to_copy():
    snap = {**BASE, "scope": [], "targets": [], "exclusions": []}
    lines = prompt.context(snap, CAT, Named(), Budget(5), files=[], confirm_pending=False).splitlines()
    assert "- still empty: client, source, scope, targets, exclusions, additional hosts, rules of engagement, brief" in lines
    assert "- name: Acme" in lines
    assert not any(line.startswith(("- client:", "- scope:", "- brief:")) for line in lines)
    assert not any("not set" in line for line in lines)


@pytest.mark.parametrize(("changes", "expected"), [
    ({"provider": "moonshot", "model": "vendor/text-model"}, ("moonshot", "vendor/text-model")),
    ({"provider": "custom", "model": "text-model"}, ("custom", "text-model")),
    ({"model": "anthropic/text-model"}, ("anthropic", "text-model")),
    ({"model": "anthropic/" + "x" * 200}, ("anthropic", "x" * 200)),
])
def test_an_unlisted_model_of_a_provider_that_is_set_up_is_accepted(changes, expected):
    clean, errors = validate(changes, BASE, CAT)
    assert errors == [] and (clean["provider"], clean["model"]) == expected
    assert start_problems({**BASE, **clean}, CAT, has_app_file=False) == []


@pytest.mark.parametrize(("changes", "needle"), [
    ({"provider": "openai", "model": "text-model"}, "is not available"),
    ({"model": "openai/text-model"}, "is not available"),
    ({"model": "text-model"}, "name its provider"),
    ({"provider": "moonshot", "model": "text model"}, "spaces"),
    ({"provider": "moonshot", "model": "x" * 201}, "200 characters"),
])
def test_an_unlisted_model_needs_a_provider_that_is_set_up_and_a_clean_id(changes, needle):
    clean, errors = validate(changes, BASE, CAT)
    assert clean == {} and len(errors) == 1 and needle in errors[0]


def test_a_saved_model_of_a_provider_that_is_not_set_up_cannot_start():
    problems = start_problems({**BASE, "provider": "openai", "model": "text-model"}, CAT, has_app_file=False)
    assert len(problems) == 1 and "no API key" in problems[0]


def test_exclusions_validate_and_appear_in_planner_tool_and_context():
    assert "exclusions" in draft.FIELDS
    assert "exclusions" in prompt.PROPOSE["function"]["parameters"]["properties"]

    clean, errors = validate({
        "exclusions": "http://admin.example.com:8443\n[2001:db8::1]:8443\n10.0.0.5:8443\npayroll\nadmin.example.com:443",
    }, BASE, CAT)
    assert errors == []
    assert clean["exclusions"] == [
        "http://admin.example.com:8443", "[2001:db8::1]:8443", "10.0.0.5:8443", "payroll", "admin.example.com:443",
    ]
    _, bad_errors = validate({"exclusions": ["not a host!"]}, BASE, CAT)
    assert bad_errors and "exclusions" in bad_errors[0]
    _, bracketed_v4_errors = validate({"exclusions": ["[10.0.0.5]:8443"]}, BASE, CAT)
    assert bracketed_v4_errors and "exclusions" in bracketed_v4_errors[0]
    assert len(placeholder_errors({"exclusions": ["none"]})) == 1

    for kind in ("general", "osint", "network"):
        for entry in ("payroll intranet", "[10.0.0.5]:8443", "10.0.0.9-1", "10.0.0.5/33"):
            clean, errors = validate({"kind": kind, "exclusions": [entry]}, BASE, CAT)
            assert clean == {} and "exclusions" in errors[0]
        clean, errors = validate({"kind": kind, "exclusions": ["10.0.0.1-9", "payroll"]}, BASE, CAT)
        assert errors == [] and clean["exclusions"] == ["10.0.0.1-9", "payroll"]

    text = prompt.context({**BASE, "exclusions": ["admin.example.com:8443"]}, CAT, Named(), Budget(5),
                          files=[], confirm_pending=False)
    assert "- exclusions: admin.example.com:8443" in text


def test_planning_runner_rebuild_named_applies_exclusions_before_scope_and_keeps_exclude_text():
    from redcell_core.engine.planning.runner import PlanningRunner

    runner = PlanningRunner(object(), "run-plan-excl")
    runner._snap = {
        **BASE,
        "scope": ["*.example.com", "b.example.com", "admin.example.com:9000", "payroll"],
        "targets": ["https://admin.example.com:443", "https://app.example.com", "https://b.example.com"],
        "exclusions": ["http://admin.example.com:8443", "b.example.com", "payroll"],
        "roe": "Do not touch legacy.example.com.",
    }
    runner._operator_texts = ["skip payroll intranet and leave db01 alone\nOut of scope:\n- Test b.example.com"]
    runner._fresh_texts = ["Test app.example.com, admin.example.com, db01 and legacy.example.com"]
    runner._rebuild_named()
    assert runner._named.hosts == {"app.example.com", "example.com"}
    assert {"admin.example.com", "b.example.com", "payroll", "db01", "legacy.example.com"} <= runner._named.excluded_hosts
