"""Pure tests for the skills package (issue #299). No database."""

from __future__ import annotations

import logging
import re
import time

import pytest
from redcell_core.engine.tools import EXECUTOR_TOOLS
from redcell_core.skills import (
    Skill,
    clear_cache,
    load_skills,
    parse_skill,
    parse_skill_text,
    render_skills,
    select_skills,
    skill_index,
)
from redcell_core.skills.registry import _matches

SHELL_BINARIES = {"curl", "hydra", "sqlmap", "ldapsearch", "id", "hostname"}

_IDENT = re.compile(r"`([a-z_][a-z0-9_]*)`")


@pytest.fixture(autouse=True)
def _clear():
    clear_cache()
    yield
    clear_cache()


def _tool_names() -> set[str]:
    return {t["function"]["name"] for t in EXECUTOR_TOOLS}


def _write(path, text):
    path.write_text(text, encoding="utf-8")
    return path


def test_parse_frontmatter_comma_list(tmp_path):
    skill = parse_skill(_write(tmp_path / "a.md", (
        "---\n"
        "name: Alpha\n"
        "description: An alpha skill.\n"
        "kinds: web, network\n"
        "keywords: foo, bar baz, qux\n"
        "---\n"
        "Body here.\n"
    )))
    assert skill is not None
    assert skill.name == "Alpha"
    assert skill.kinds == ["web", "network"]
    assert skill.keywords == ["foo", "bar baz", "qux"]
    assert skill.body == "Body here."


def test_parse_frontmatter_bracket_list(tmp_path):
    skill = parse_skill(_write(tmp_path / "b.md", (
        "---\n"
        "name: Beta\n"
        "description: A beta skill.\n"
        "keywords: [one, two, three]\n"
        "tools: [nmap_scan, record_finding]\n"
        "---\n"
        "Beta body.\n"
    )))
    assert skill is not None
    assert skill.keywords == ["one", "two", "three"]
    assert skill.tools == ["nmap_scan", "record_finding"]
    assert skill.kinds == []


def test_comment_after_a_frontmatter_value_is_dropped():
    skill = parse_skill_text(
        "---\n"
        "name: Gamma # the short name\n"
        "description: \"Covers issue #4 # and more\" # one line\n"
        "kinds: [network, general] # comment\n"
        "keywords: # one on each line\n"
        "  - c#  # the language\n"
        "  - 'a # b' # quoted\n"
        "  # not a keyword\n"
        "tools: nmap_scan, record_finding # both\n"
        "public_targets_only: true # reason\n"
        "---\n"
        "Gamma body.\n"
    )
    assert skill.name == "Gamma"
    assert skill.description == "Covers issue #4 # and more"
    assert skill.kinds == ["network", "general"]
    assert skill.keywords == ["c#", "a # b"]
    assert skill.tools == ["nmap_scan", "record_finding"]
    assert skill.public_targets_only is True


@pytest.mark.parametrize("raw,shown", [
    ("Don't touch C# code # note", "Don't touch C# code"),
    ("'It''s # one' # note", "It's # one"),
    ('"a \\" # b" # note', 'a " # b'),
    ('"first # line\n  second # line" # note', "first # line second # line"),
    ("first # note\n  second # note", "first second"),
    (">-\n  folded # text", "folded # text"),
])
def test_comment_in_a_description(raw, shown):
    assert parse_skill_text(f"---\nname: Delta\ndescription: {raw}\n---\nBody.\n").description == shown


@pytest.mark.parametrize(("raw", "expected"), [
    ('["login, admin", xss]', ["login, admin", "xss"]),
    ("['login, admin', xss]", ["login, admin", "xss"]),
    ('[xss, "a, b"]', ["xss", "a, b"]),
    (r'["say \"a, b\"", c]', ['say "a, b"', "c"]),
    ("['it''s, fine', c]", ["it's, fine", "c"]),
    ('[\n  "login, admin",\n  xss\n  ]', ["login, admin", "xss"]),
    ("[don't, stop]", ["don't", "stop"]),
])
def test_a_quoted_comma_stays_inside_a_bracket_list_item(raw, expected):
    text = f"---\nname: k\ndescription: d\nkeywords: {raw}\n---\nBody.\n"
    assert parse_skill_text(text).keywords == expected


def test_parse_missing_optional_fields(tmp_path):
    skill = parse_skill(_write(tmp_path / "c.md", (
        "---\n"
        "name: Gamma\n"
        "description: Minimal skill.\n"
        "---\n"
        "Gamma body.\n"
    )))
    assert skill is not None
    assert skill.kinds == []
    assert skill.keywords == []
    assert skill.tools == []


def test_malformed_file_skipped(tmp_path):
    no_fm = parse_skill(_write(tmp_path / "d.md", "Just body, no frontmatter.\n"))
    assert no_fm is None
    no_name = parse_skill(_write(tmp_path / "e.md", (
        "---\ndescription: no name.\n---\nBody.\n"
    )))
    assert no_name is None
    empty_body = parse_skill(_write(tmp_path / "f.md", (
        "---\nname: X\ndescription: Y\n---\n\n"
    )))
    assert empty_body is None


def test_non_utf8_file_skipped_not_fatal(tmp_path, caplog):
    _write(tmp_path / "good.md", (
        "---\nname: Good\ndescription: A good skill.\nkeywords: [alpha, beta, gamma]\n"
        "---\nGood body.\n"
    ))
    bad = tmp_path / "bad.md"
    bad.write_bytes(b"---\nname: Bad\xe9\ndescription: A bad skill.\n---\nBad body.\n")
    with caplog.at_level(logging.WARNING):
        assert parse_skill(bad) is None
    assert "skill unreadable" in caplog.text
    skills = load_skills(extra_dir=tmp_path)
    assert any(s.name == "Good" and not s.builtin for s in skills)
    assert len(skills) >= 10


def test_builtin_skills_valid():
    skills = load_skills()
    assert len(skills) >= 10
    for skill in skills:
        assert skill.builtin is True
        assert skill.name
        assert skill.description
        assert len(skill.keywords) >= 3, skill.name
        assert skill.body.strip()


def test_builtin_names_unique():
    names = [s.name for s in load_skills()]
    assert len(names) == len(set(names))


def test_user_skill_overrides_builtin(tmp_path):
    builtin = load_skills()
    target = builtin[0]
    clear_cache()
    _write(tmp_path / "override.md", (
        f"---\nname: {target.name}\ndescription: Overridden.\nkeywords: [a, b, c]\n"
        "---\nOverridden body.\n"
    ))
    skills = load_skills(extra_dir=tmp_path)
    match = [s for s in skills if s.name == target.name]
    assert len(match) == 1
    assert match[0].description == "Overridden."
    assert match[0].builtin is False
    assert len(skills) == len(builtin)


def test_user_skill_in_subdir(tmp_path):
    sub = tmp_path / "custom"
    sub.mkdir()
    _write(sub / "SKILL.md", (
        "---\nname: Custom One\ndescription: A custom skill.\nkeywords: [widget, gadget, gizmo]\n"
        "---\nCustom body.\n"
    ))
    skills = load_skills(extra_dir=tmp_path)
    assert any(s.name == "Custom One" and not s.builtin for s in skills)


def test_kind_filtering():
    code_only = Skill(name="C", description="d", kinds=["code"],
                      keywords=["secret", "token"], body="b")
    anykind = Skill(name="A", description="d", kinds=[],
                    keywords=["secret", "token"], body="b")
    pool = [code_only, anykind]
    web = select_skills("find a secret token", kind="web", skills=pool, limit=5)
    assert code_only not in web
    assert anykind in web
    code = select_skills("find a secret token", kind="code", skills=pool, limit=5)
    assert code_only in code


def test_scoring_picks_expected_skill():
    skills = load_skills()
    smb = select_skills("Enumerate SMB shares on 10.0.0.5", kind="network", skills=skills)
    assert smb
    assert smb[0].name == "SMB and Windows service enumeration"

    sqli = select_skills("Test the login form for SQL injection", kind="network", skills=skills)
    assert sqli
    assert sqli[0].name == "SQL injection testing"

    secrets = select_skills("Review the repository for hardcoded credentials",
                            kind="code", skills=skills)
    assert secrets
    assert secrets[0].name == "Secrets and credentials in source code"


def test_limit_respected():
    skills = load_skills()
    picked = select_skills("web app recon and content discovery with directory enumeration",
                           kind="network", skills=skills, limit=1)
    assert len(picked) <= 1


def test_unrelated_objective_selects_nothing():
    skills = load_skills()
    assert select_skills("order more printer paper for the office", skills=skills) == []


def test_render_respects_max_chars():
    skills = load_skills()
    picked = select_skills("web app recon, sql injection and xss", kind="network",
                           skills=skills, limit=3)
    assert picked
    rendered = render_skills(picked, max_chars=400)
    assert len(rendered) <= 400
    assert rendered

    big = render_skills(picked, max_chars=100000)
    assert all(s.name in big for s in picked)


def test_skill_index_shape():
    index = skill_index(load_skills())
    assert index
    first = index[0]
    assert set(first) == {"name", "description", "kinds", "keywords", "builtin"}


def test_builtin_only_references_real_tools():
    tool_names = _tool_names()
    allowed = tool_names | SHELL_BINARIES
    for skill in load_skills():
        for token in _IDENT.findall(skill.body):
            assert token in allowed, f"{skill.name}: unknown token `{token}`"
        for tool in skill.tools:
            assert tool in allowed, f"{skill.name}: unknown tool `{tool}`"


def test_builtin_kinds_are_real_session_kinds():
    from redcell_core.engine.kinds.registry import KINDS

    for skill in load_skills():
        assert skill.kinds, skill.name
        assert set(skill.kinds) <= set(KINDS), skill.name


def _kw_skill(name, keywords, kinds=None, public_only=False):
    return Skill(name=name, description="d", kinds=kinds or [], keywords=keywords, body="b",
                 public_targets_only=public_only)


def test_single_weak_keyword_is_not_enough():
    pool = [_kw_skill("Alpha", ["widget", "gadget"])]
    assert select_skills("check the widget", skills=pool) == []
    assert [s.name for s in select_skills("check the widget gadget", skills=pool)] == ["Alpha"]


def test_kind_only_match_is_not_enough():
    pool = [_kw_skill("Net", ["smb", "shares"], kinds=["network"])]
    assert select_skills("look around the box", kind="network", skills=pool) == []


def test_runner_up_must_score_close_to_the_best():
    strong = _kw_skill("Strong", ["one", "two", "three", "four", "five", "six"])
    weak = _kw_skill("Weak", ["one", "two"])
    close = _kw_skill("Close", ["one", "two", "three"])
    text = "one two three four five six"
    assert [s.name for s in select_skills(text, skills=[strong, weak])] == ["Strong"]
    assert [s.name for s in select_skills(text, skills=[strong, weak, close])] == ["Strong", "Close"]


def test_public_only_skill_skipped_for_internal_targets():
    pool = [_kw_skill("Footprint", ["subdomain", "subdomains", "dns"], public_only=True)]
    for target in ("http://localhost:8081/", "10.0.0.5", "192.168.1.20", "127.0.0.1",
                   "intranet.corp.internal", "printer.local", "app.localhost"):
        assert select_skills(f"enumerate dns subdomains of {target}", skills=pool) == [], target
    assert select_skills("enumerate dns subdomains of example.com", skills=pool)
    assert select_skills("enumerate dns subdomains of 8.8.8.8", skills=pool)
    assert select_skills("enumerate dns subdomains", skills=pool)


def test_public_only_uses_session_targets_when_objective_names_no_host():
    pool = [_kw_skill("Footprint", ["subdomain", "subdomains", "dns"], public_only=True)]
    assert select_skills("enumerate dns subdomains", skills=pool, targets=["http://10.1.2.3"]) == []
    assert select_skills("enumerate dns subdomains", skills=pool, targets=["https://example.com"])
    assert select_skills("enumerate dns subdomains of example.com", skills=pool,
                         targets=["http://10.1.2.3"])


def test_public_targets_only_frontmatter(tmp_path):
    flagged = parse_skill(_write(tmp_path / "f.md", (
        "---\nname: F\ndescription: d.\nkeywords: [a, b, c]\npublic_targets_only: true\n---\nBody.\n"
    )))
    plain = parse_skill(_write(tmp_path / "p.md", (
        "---\nname: P\ndescription: d.\nkeywords: [a, b, c]\n---\nBody.\n"
    )))
    assert flagged.public_targets_only is True
    assert plain.public_targets_only is False
    osint = next(s for s in load_skills() if s.name == "Passive OSINT and subdomain enumeration")
    assert osint.public_targets_only is True


def test_default_credentials_on_localhost_picks_only_auth():
    skills = load_skills()
    for kind in ("network", "osint"):
        picked = select_skills(
            "Check the login page at http://localhost:8081/login.php for default credentials, "
            "session cookie flags and user enumeration on the external facing app",
            kind=kind, skills=skills)
        names = [s.name for s in picked]
        assert "Passive OSINT and subdomain enumeration" not in names
        if kind == "network":
            assert names == ["Authentication and session testing"]


def test_osint_still_selected_for_public_domain():
    picked = select_skills("Enumerate subdomains of example.com passively", kind="osint",
                           skills=load_skills())
    assert [s.name for s in picked] == ["Passive OSINT and subdomain enumeration"]


def test_boost_breaks_a_tie_but_never_qualifies_alone():
    a = _kw_skill("Alpha", ["widget", "gadget"])
    b = _kw_skill("Beta", ["widget", "gadget"])
    text = "check the widget gadget"
    assert [s.name for s in select_skills(text, skills=[a, b], limit=1)] == ["Alpha"]
    assert [s.name for s in select_skills(text, skills=[a, b], limit=1, boost=("beta",))] == ["Beta"]
    assert select_skills("check the widget", skills=[a, b], boost=("Alpha", "Beta")) == []
    assert select_skills("look around the box", skills=[a], boost=("alpha",)) == []


def test_boost_matches_a_keyword_tag():
    a = _kw_skill("Alpha", ["widget", "gadget"])
    b = _kw_skill("Beta", ["widget", "gadget", "gizmo"])
    picked = select_skills("check the widget gadget", skills=[a, b], limit=1, boost=("gizmo",))
    assert [s.name for s in picked] == ["Beta"]


def test_kind_default_skills_keep_existing_selections():
    from redcell_core.engine.kinds import get_kind

    skills = load_skills()
    cases = [
        ("Enumerate SMB shares on 10.0.0.5", "network", None),
        ("Test the login form for SQL injection", "network", None),
        ("Review the repository for hardcoded credentials", "code", None),
        ("web app recon and content discovery with directory enumeration", "network", 1),
        ("web app recon, sql injection and xss", "network", 3),
        ("Enumerate subdomains of example.com passively", "osint", None),
        ("Check the login page at http://localhost:8081/login.php for default credentials, "
         "session cookie flags and user enumeration on the external facing app", "network", None),
        ("Check the login page at http://localhost:8081/login.php for default credentials, "
         "session cookie flags and user enumeration on the external facing app", "osint", None),
        ("order more printer paper for the office", "general", None),
    ]
    for objective, kind, limit in cases:
        kw = {"limit": limit} if limit else {}
        plain = select_skills(objective, kind=kind, skills=skills, **kw)
        boosted = select_skills(objective, kind=kind, skills=skills,
                                boost=get_kind(kind).default_skills, **kw)
        assert [s.name for s in boosted] == [s.name for s in plain], objective


def test_kind_default_skills_name_real_playbooks():
    from redcell_core.engine.kinds import KINDS

    names = {s.name.lower() for s in load_skills()}
    for kind in KINDS.values():
        for name in kind.default_skills:
            assert name.lower() in names, (kind.id, name)
        eligible = {s.name.lower() for s in load_skills() if not s.kinds or kind.id in s.kinds}
        assert {n.lower() for n in kind.default_skills} <= eligible, kind.id


def test_render_gives_each_skill_an_equal_share():
    long = Skill(name="Long", description="d", body="a" * 9000)
    short = Skill(name="Short", description="d", body="closing step")
    rendered = render_skills([long, short], max_chars=2000)
    assert len(rendered) <= 2000
    assert rendered.endswith("closing step")


def test_parse_skill_warns_on_unknown_kind(tmp_path, caplog, monkeypatch):
    import logging

    from redcell_core.skills.loader import SESSION_KINDS

    skill_dir = tmp_path / "web-demo"
    skill_dir.mkdir()
    skill_file = skill_dir / "SKILL.md"
    skill_file.write_text(
        "---\nname: web-demo\ndescription: Demo playbook.\nkinds: [web]\n---\n\nCheck the app.\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(logging.getLogger("redcell"), "propagate", True)
    with caplog.at_level(logging.WARNING, logger="redcell.skills.loader"):
        loaded = load_skills(extra_dir=tmp_path)
    assert any(s.name == "web-demo" for s in loaded)
    warning = "\n".join(r.getMessage() for r in caplog.records)
    assert str(skill_file) in warning
    assert "unknown kinds: web" in warning
    for kind in SESSION_KINDS:
        assert kind in warning



@pytest.mark.parametrize("front, field, value", [
    ('keywords: ["first\n  second # line"]', "keywords", ["first second # line"]),
    ('keywords: ["first\n  # second", b] # both', "keywords", ["first # second", "b"]),
    ("keywords: [a, # one\n  b # two\n  ]", "keywords", ["a", "b"]),
    ('description:\n  "first # line\n  second # line" # note', "description", "first # line second # line"),
    ('description: "first\n  # second"', "description", "first # second"),
    ("description: it is\n  plain # note\n  text", "description", "it is plain text"),
])
def test_frontmatter_quotes_stay_open_over_several_lines(front, field, value):
    extra = "" if field == "description" else "description: d\n"
    skill = parse_skill_text(f"---\nname: n\n{extra}{front}\n---\nBody")
    assert getattr(skill, field) == value


@pytest.mark.parametrize("term,haystack,found", [
    (".env", "look for .env files", True),
    (".git", "is .git exposed", True),
    ("c++", "review the c++ service", True),
    ("c#", "a c# api", True),
    ("sql", "a nosql store", False),
    (".env", "read config.env", False),
])
def test_keywords_match_whole_words(term, haystack, found):
    assert _matches(term, haystack) is found


def test_an_open_bracket_before_many_hash_signs_is_read_in_linear_time():
    hashes = "#" * (1 << 20)
    started = time.perf_counter()
    text = f"---\nname: x\ndescription: [{hashes}\n---\nbody"
    assert parse_skill_text(text).description == f"[{hashes}"
    # The scan took over 30 seconds here when each # searched the rest of the value.
    assert time.perf_counter() - started < 5
