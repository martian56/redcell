"""Database overlay for playbooks: resolution, validation and engine use. No database."""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from redcell_core.engine.kinds import KINDS
from redcell_core.engine.runner import LiveRunner
from redcell_core.skills import (
    MAX_SKILL_BYTES,
    SESSION_KINDS,
    SkillError,
    clear_cache,
    load_skills,
    resolve_skills,
    valid_skill_name,
    validate_custom_skill,
)

SQLI = "SQL injection testing"
XSS = "Cross-site scripting testing"


@dataclass
class Row:
    name: str
    body: str | None
    enabled: bool = True


@pytest.fixture(autouse=True)
def _clear():
    clear_cache()
    yield
    clear_cache()


def _doc(name: str | None, description: str = "Custom playbook.", kinds: str = "",
         keywords: str = "widget, gadget", body: str = "Do the custom thing.") -> str:
    lines = ["---"]
    if name is not None:
        lines.append(f"name: {name}")
    lines.append(f"description: {description}")
    if kinds:
        lines.append(f"kinds: {kinds}")
    lines.append(f"keywords: {keywords}")
    lines.append("---")
    lines.append(body)
    return "\n".join(lines) + "\n"


def _by_name(skills):
    return {s.name: s for s in skills}


def _runner(playbooks, kind: str = "general") -> LiveRunner:
    r = LiveRunner(object(), "run-overlay")
    r.kind = kind
    r._playbooks = playbooks
    return r


def test_no_rows_matches_file_skills():
    base = load_skills()
    resolved = resolve_skills([])
    assert [s.name for s in resolved] == [s.name for s in base]
    assert all(s.source == "builtin" and s.enabled and not s.customized for s in resolved)
    assert all(not s.overrides_builtin for s in resolved)


def test_custom_row_adds_a_playbook():
    resolved = _by_name(resolve_skills([Row("Widget audit", _doc("Widget audit"))]))
    skill = resolved["Widget audit"]
    assert skill.source == "custom"
    assert skill.customized
    assert not skill.overrides_builtin
    assert skill.keywords == ["widget", "gadget"]
    assert skill.body == "Do the custom thing."
    assert skill.text.startswith("---")


def test_custom_row_overrides_builtin_case_insensitively():
    base_count = len(load_skills())
    rows = [Row(SQLI.lower(), _doc(None, body="Replacement guidance."))]
    resolved = resolve_skills(rows)
    assert len(resolved) == base_count
    match = [s for s in resolved if s.name.lower() == SQLI.lower()]
    assert len(match) == 1
    assert match[0].source == "custom"
    assert match[0].overrides_builtin
    assert match[0].body == "Replacement guidance."


def test_disabled_row_hides_builtin_unless_asked():
    rows = [Row(SQLI, None, enabled=False)]
    assert SQLI not in _by_name(resolve_skills(rows))
    every = _by_name(resolve_skills(rows, include_disabled=True))
    assert every[SQLI].enabled is False
    assert every[SQLI].source == "builtin"
    assert every[SQLI].customized


def test_disabled_custom_row_is_hidden():
    rows = [Row("Widget audit", _doc("Widget audit"), enabled=False)]
    assert "Widget audit" not in _by_name(resolve_skills(rows))
    assert _by_name(resolve_skills(rows, include_disabled=True))["Widget audit"].enabled is False


def test_removing_rows_restores_builtin_and_cache_is_untouched():
    resolve_skills([Row(SQLI, _doc(SQLI, body="Replaced.")), Row(XSS, None, enabled=False)])
    restored = _by_name(resolve_skills([]))
    assert restored[SQLI].source == "builtin"
    assert restored[SQLI].body != "Replaced."
    assert restored[XSS].enabled
    assert all(s.enabled and not s.customized for s in load_skills())


def test_bodyless_row_for_unknown_name_is_ignored():
    names = [s.name for s in resolve_skills([Row("Nothing here", None, enabled=False)], include_disabled=True)]
    assert "Nothing here" not in names


def test_unparseable_stored_body_is_skipped():
    names = [s.name for s in resolve_skills([Row("Broken", "no frontmatter at all")])]
    assert "Broken" not in names


def test_directory_skill_overriding_builtin_is_flagged(tmp_path):
    (tmp_path / "sqli.md").write_text(_doc(SQLI), encoding="utf-8")
    resolved = _by_name(resolve_skills([], base=load_skills(tmp_path)))
    assert resolved[SQLI].source == "directory"
    assert resolved[SQLI].overrides_builtin


def test_session_kinds_match_engine_kinds():
    assert set(SESSION_KINDS) == set(KINDS)


def test_validate_accepts_and_fills_missing_name():
    skill = validate_custom_skill("Widget audit", _doc(None, kinds="network, code"))
    assert skill.name == "Widget audit"
    assert skill.kinds == ["network", "code"]
    assert skill.source == "custom"


def test_validate_normalizes_crlf():
    skill = validate_custom_skill("Widget audit", _doc("Widget audit").replace("\n", "\r\n"))
    assert "\r" not in skill.text
    assert skill.body == "Do the custom thing."


@pytest.mark.parametrize("name", ["", " lead", "trail ", "a/b", "../x", "a\nb", "x" * 81, "a  b", "-x"])
def test_invalid_names(name):
    assert not valid_skill_name(name)
    with pytest.raises(SkillError, match="name must be"):
        validate_custom_skill(name, _doc(None))


@pytest.mark.parametrize("name", [SQLI, XSS, "Linux privilege escalation", "a", "web-recon_v2.1", "Probe (fast)"])
def test_valid_names(name):
    assert valid_skill_name(name)


@pytest.mark.parametrize(("text", "message"), [
    ("no frontmatter", "frontmatter block"),
    (_doc("Widget audit", description=""), "missing a description"),
    (_doc("Widget audit", body=""), "body after the frontmatter is empty"),
    (_doc("Other name"), "does not match"),
    (_doc("Widget audit", kinds="network, web"), "unknown kinds: web"),
])
def test_validate_rejections(text, message):
    with pytest.raises(SkillError, match=message):
        validate_custom_skill("Widget audit", text)


def test_validate_rejects_oversize_body():
    big = _doc("Widget audit", body="x" * (MAX_SKILL_BYTES + 1))
    with pytest.raises(SkillError, match="larger than 64 KB"):
        validate_custom_skill("Widget audit", big)


def test_engine_does_not_select_disabled_playbook():
    objective = "Enumerate SMB shares on 10.0.0.5"
    smb = "SMB and Windows service enumeration"
    enabled_names = [s.name for s in _runner(resolve_skills([]))._select_playbooks(objective, None)[0]]
    assert smb in enabled_names
    r = _runner(resolve_skills([Row(smb, None, enabled=False)]))
    chosen, unknown = r._select_playbooks(objective, None)
    assert smb not in [s.name for s in chosen]
    assert unknown == []


def test_engine_reports_forced_disabled_playbook_as_unknown():
    r = _runner(resolve_skills([Row(XSS, None, enabled=False)]))
    chosen, unknown = r._select_playbooks("look around", [XSS])
    assert XSS not in [s.name for s in chosen]
    assert unknown == [XSS]


def test_engine_list_skills_omits_disabled_and_includes_custom():
    rows = [Row(XSS, None, enabled=False), Row("Widget audit", _doc("Widget audit", kinds="general"))]
    out = _runner(resolve_skills(rows))._list_skills()
    names = {s["name"] for s in out["skills"]}
    assert XSS not in names
    assert "Widget audit" in names


def test_engine_selects_and_forces_custom_playbook():
    r = _runner(resolve_skills([Row("Widget audit", _doc("Widget audit"))]))
    chosen, _ = r._select_playbooks("audit the widget and gadget inventory", None)
    assert "Widget audit" in [s.name for s in chosen]
    forced, unknown = r._select_playbooks("anything", ["widget audit"])
    assert [s.name for s in forced][:1] == ["Widget audit"]
    assert unknown == []


def test_engine_falls_back_to_file_skills_before_load():
    r = LiveRunner(object(), "run-overlay")
    r.kind = "general"
    assert r._playbooks is None
    chosen, _ = r._select_playbooks("look around", [XSS])
    assert XSS in [s.name for s in chosen]
