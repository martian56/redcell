"""Reading plugin archives, and how imported skills join the playbooks. No database."""

from __future__ import annotations

import io
import json
import stat
import zipfile
from dataclasses import dataclass

import pytest
from redcell_core.engine.runner import LiveRunner
from redcell_core.skills import MAX_SKILL_BYTES, clear_cache, parse_skill_text, resolve_skills, select_skills
from redcell_core.skills import plugins as plugins_mod
from redcell_core.skills.plugins import PluginError, clean_text, read_plugin

MANIFEST = {"name": "lab-skills", "description": "Lab playbooks.", "version": "1.2.0",
            "author": {"name": "Lab team"}, "homepage": "https://example.com/lab", "license": "MIT"}


@pytest.fixture(autouse=True)
def _clear():
    clear_cache()
    yield
    clear_cache()


def _skill(name: str, description: str = "Does a thing.", body: str = "Do the thing.") -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n\n{body}\n"


def _zip(files: dict[str, str | bytes], root: str = "") -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path, content in files.items():
            z.writestr(root + path, content)
    return out.getvalue()


def _by_name(bundle):
    return {k.name: k for k in bundle.skills}


def test_reads_the_plugin_layout():
    bundle = read_plugin(_zip({
        ".redcell-plugin/plugin.json": json.dumps(MANIFEST),
        "README.md": "hello",
        "skills/graphql/SKILL.md": _skill("graphql-testing"),
        "skills/graphql/references/a.md": "a",
        "skills/graphql/scripts/run.py": "print()",
        "skills/jwt/SKILL.md": _skill("jwt-testing"),
        "docs/SKILL.md": _skill("not-a-skill"),
    }, root="lab-skills-abc123/"), "repo")
    assert (bundle.name, bundle.version, bundle.author) == ("lab-skills", "1.2.0", "Lab team")
    assert (bundle.license, bundle.homepage) == ("MIT", "https://example.com/lab")
    skills = _by_name(bundle)
    assert set(skills) == {"graphql-testing", "jwt-testing"}
    assert skills["graphql-testing"].extra_files == 2
    assert skills["jwt-testing"].extra_files == 0
    assert all(k.reason is None for k in bundle.skills)
    assert "Do the thing." in skills["jwt-testing"].text


def test_manifest_at_the_root():
    bundle = read_plugin(_zip({"plugin.json": json.dumps({"name": "flat", "author": "Someone"}),
                               "skills/a/SKILL.md": _skill("alpha")}), "repo")
    assert (bundle.name, bundle.author, bundle.version) == ("flat", "Someone", "")


def test_no_manifest_finds_every_skill_and_uses_the_repository_name():
    bundle = read_plugin(_zip({"Skills/web/offensive-sqli/SKILL.md": _skill("offensive-sqli"),
                               "other/deep/down/SKILL.md": _skill("deep")}, root="r-1/"), "library")
    assert bundle.name == "library"
    assert set(_by_name(bundle)) == {"offensive-sqli", "deep"}


@pytest.mark.parametrize("raw", ["{not json", "[1, 2]", "[" * 60_000])
def test_bad_manifest_is_refused(raw):
    with pytest.raises(PluginError, match="plugin.json"):
        read_plugin(_zip({"plugin.json": raw, "skills/a/SKILL.md": _skill("alpha")}), "repo")


def test_manifest_fields_are_cleaned():
    bundle = read_plugin(_zip({
        "plugin.json": json.dumps({"name": "a\x00b\u202e\ud800c", "version": 2, "description": ["x"],
                                   "homepage": "javascript:alert(1)", "author": {"name": 5}}),
        "skills/a/SKILL.md": _skill("alpha")}), "repo")
    assert bundle.name == "abc"
    assert (bundle.version, bundle.description, bundle.homepage, bundle.author) == ("2", "", "", "5")


@pytest.mark.parametrize(("value", "limit", "expected"), [
    (" a\n b\tc ", 10, "a b c"),
    ("a\u200bb\x07c", 9, "abc"),
    ("abcdef", 3, "abc"),
    (3, 5, "3"),
    (1.5, 10, "1.5"),
    (True, 5, ""),
    (None, 5, ""),
    (["x"], 10, ""),
])
def test_clean_text(value, limit, expected):
    assert clean_text(value, limit) == expected


@pytest.mark.parametrize(("front", "expected"), [
    ("description: >\n  First line\n  second: line\n\n  third # line\nlicense: MIT", "First line second: line third # line"),
    ("description: |-\n    One\n    two\nmetadata:\n  name: other\n  description: nested", "One two"),
    ('description: "Say \\"hi\\": now"', 'Say "hi": now'),
    ("description: 'It''s fine'\nallowed-tools: [Bash, Read]", "It's fine"),
    ("description: Use when: testing\n  more here", "Use when: testing more here"),
    ("description: " + "long " * 200, ("long " * 200).strip()),
])
def test_third_party_frontmatter(front, expected):
    bundle = read_plugin(_zip({"s/x/SKILL.md": f"---\nname: \"x-skill\"\n{front}\n---\nBody.\n"}), "repo")
    skill = bundle.skills[0]
    assert skill.reason is None
    assert skill.name == "x-skill"
    assert skill.description == expected


def test_indented_comments_are_not_part_of_a_value():
    text = ("---\nname: k\n  # the name\ndescription: >\n  # kept\n  Text\npublic_targets_only: true\n"
            "  # Public assets only\n---\nBody.\n")
    skill = parse_skill_text(text)
    assert (skill.name, skill.description, skill.public_targets_only) == ("k", "# kept Text", True)


def test_a_hash_line_inside_a_quoted_value_is_kept():
    text = '---\nname: k\ndescription: "Test URL\n  #fragment identifiers"\n---\nBody.\n'
    assert parse_skill_text(text).description == "Test URL #fragment identifiers"


def test_a_comment_after_a_quoted_value_closes_is_dropped():
    text = '---\nname: k\ndescription: "First\n  # kept\n  second"\n  # note\n---\nBody.\n'
    assert parse_skill_text(text).description == "First # kept second"


def test_an_escaped_quote_does_not_close_the_value():
    text = '---\nname: k\ndescription: "a \\"\n  # kept\n  b"\n---\nBody.\n'
    assert parse_skill_text(text).description == 'a " # kept b'


def test_a_doubled_apostrophe_does_not_close_the_value():
    text = "---\nname: k\ndescription: 'Match\n  ''quoted''\n  #fragment\n  identifiers'\n  # note\n---\nBody.\n"
    assert parse_skill_text(text).description == "Match 'quoted' #fragment identifiers"


def test_uniformly_indented_frontmatter_is_read():
    text = "---\n# notes\n  name: k\n  description: >\n    First\n    second: line\n  keywords:\n  - one\n---\nBody.\n"
    skill = parse_skill_text(text)
    assert (skill.name, skill.description, skill.keywords) == ("k", "First second: line", ["one"])


def test_block_list_keywords_are_read():
    text = "---\nname: k\ndescription: d\nkeywords:\n- one\n- \"Two words\"\n---\nBody.\n"
    skill = resolve_skills([Row("k", text)])
    assert next(s for s in skill if s.name == "k").keywords == ["one", "two words"]


def test_invalid_skills_are_reported_with_a_reason():
    bundle = read_plugin(_zip({
        "skills/big/SKILL.md": _skill("big-one", body="x" * MAX_SKILL_BYTES),
        "skills/broken/SKILL.md": "no frontmatter here",
        "skills/unclosed/SKILL.md": "---\nname: open\n",
        "skills/nodesc/SKILL.md": "---\nname: nodesc\n---\nBody.\n",
        "skills/badname/SKILL.md": _skill("../../etc/passwd"),
        "skills/binary/SKILL.md": b"\xff\xfe\x00\x01",
        "skills/nul/SKILL.md": _skill("nul", body="a\x00b"),
        "skills/hidden/SKILL.md": _skill("hidden", body="ok\U000e0041\U000e0042"),
        "skills/one/SKILL.md": _skill("Same Name"),
        "skills/two/SKILL.md": _skill("same-name"),
        "skills/fine/SKILL.md": _skill("fine"),
    }), "repo")
    by_path = {k.path.split("/")[-2]: k for k in bundle.skills}
    assert "larger than 1 MB" in by_path["big"].reason
    assert by_path["big"].name == "big-one" and by_path["big"].text == ""
    assert "frontmatter" in by_path["broken"].reason and by_path["broken"].name == "broken"
    assert by_path["unclosed"].reason
    assert "description" in by_path["nodesc"].reason
    assert "name must be" in by_path["badname"].reason
    assert "UTF-8" in by_path["binary"].reason
    assert "plain text" in by_path["nul"].reason
    assert "hidden" in by_path["hidden"].reason
    assert by_path["one"].reason is None
    assert "same name" in by_path["two"].reason
    assert by_path["fine"].reason is None


def test_unsafe_paths_and_symlinks_are_ignored(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for path in ("../../evil/SKILL.md", "/abs/SKILL.md", "C:/win/SKILL.md", "a/../../up/SKILL.md",
                     "..\\back\\SKILL.md"):
            z.writestr(path, _skill("evil"))
        link = zipfile.ZipInfo("skills/link/SKILL.md")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(link, "/etc/passwd")
        z.writestr("skills/ok/SKILL.md", _skill("ok"))
    bundle = read_plugin(out.getvalue(), "repo")
    assert [k.name for k in bundle.skills] == ["ok"]
    assert list(tmp_path.iterdir()) == []


def test_archive_limits(monkeypatch):
    many = _zip({f"f{i}.txt": "x" for i in range(30)} | {"skills/a/SKILL.md": _skill("alpha")})
    monkeypatch.setattr(plugins_mod, "MAX_FILES", 20)
    with pytest.raises(PluginError, match="more than 20 files"):
        read_plugin(many, "repo")
    monkeypatch.setattr(plugins_mod, "MAX_FILES", 10)
    with pytest.raises(PluginError, match="more than 10 files"):
        read_plugin(many, "repo")
    monkeypatch.undo()

    bomb = _zip({"zeros.bin": b"\0" * (3 * 1024 * 1024), "skills/a/SKILL.md": _skill("alpha")})
    assert len(bomb) < 50_000
    monkeypatch.setattr(plugins_mod, "MAX_UNPACKED_BYTES", 2 * 1024 * 1024)
    with pytest.raises(PluginError, match="unpacks to more than"):
        read_plugin(bomb, "repo")
    monkeypatch.setattr(plugins_mod, "MAX_ARCHIVE_BYTES", 10)
    with pytest.raises(PluginError, match="archive is larger"):
        read_plugin(bomb, "repo")


def test_an_entry_that_lies_about_its_size_is_not_unpacked_whole():
    text = _skill("liar", body="y" * (2 * 1024 * 1024))
    data = bytearray(_zip({"skills/liar/SKILL.md": text}))
    at = data.rfind(b"PK\x01\x02")
    data[at + 24:at + 28] = (100).to_bytes(4, "little")
    skill = read_plugin(bytes(data), "repo").skills[0]
    assert skill.reason
    assert skill.text == ""


@pytest.mark.parametrize("data", [b"", b"not a zip", _zip({"skills/a/SKILL.md": _skill("a")})[:-30]])
def test_unreadable_archives(data):
    with pytest.raises(PluginError):
        read_plugin(data, "repo")


def test_archive_without_skills():
    with pytest.raises(PluginError, match="no SKILL.md"):
        read_plugin(_zip({"README.md": "hi"}), "repo")


@dataclass
class Row:
    name: str
    body: str | None
    enabled: bool = True
    plugin_id: str | None = None


@dataclass
class Bundle:
    name: str
    enabled: bool


def _resolved(rows, enabled: bool, **kw):
    return {s.name: s for s in resolve_skills(rows, plugins={"plg-1": Bundle("lab-skills", enabled)}, **kw)}


def test_plugin_switch_decides_whether_its_skills_are_offered():
    rows = [Row("graphql-testing", _skill("graphql-testing"), plugin_id="plg-1"),
            Row("jwt-testing", _skill("jwt-testing"), enabled=False, plugin_id="plg-1")]
    assert "graphql-testing" not in _resolved(rows, False)
    listed = _resolved(rows, False, include_disabled=True)["graphql-testing"]
    assert (listed.enabled, listed.source, listed.plugin_name) == (False, "plugin", "lab-skills")
    on = _resolved(rows, True)
    assert "graphql-testing" in on
    assert "jwt-testing" not in on


def test_plugin_skill_never_replaces_a_shipped_playbook():
    name = "SQL injection testing"
    for row_enabled in (True, False):
        rows = [Row(name, _skill(name, body="Replaced."), enabled=row_enabled, plugin_id="plg-1")]
        for enabled in (True, False):
            skill = _resolved(rows, enabled)[name]
            assert (skill.source, skill.enabled, skill.customized) == ("builtin", True, False)
            assert "Replaced." not in skill.body


def test_skills_without_kinds_or_keywords_are_still_selected():
    rows = [
        Row("offensive-graphql", _skill("offensive-graphql", "Testing guide for introspection."), plugin_id="plg-1"),
        Row("ad-attacks", _skill("ad-attacks", "Use for Active Directory, constrained delegation, and more."),
            plugin_id="plg-1"),
    ]
    pool = [s for s in _resolved(rows, True).values() if s.plugin_id]
    for kind in ("network", "general", "code"):
        assert [s.name for s in select_skills("Look at the GraphQL endpoint", kind, skills=pool)] == ["offensive-graphql"]
    picked = select_skills("Check constrained delegation on the domain", "network", skills=pool)
    assert [s.name for s in picked] == ["ad-attacks"]
    assert select_skills("Run a security testing review of the web application", "network", skills=pool) == []


def test_enabled_plugin_skill_reaches_an_executor():
    rows = [Row("offensive-graphql", _skill("offensive-graphql", "d" * 900), plugin_id="plg-1")]
    r = LiveRunner(object(), "run-plugins")
    r.kind = "network"
    r._playbooks = list(_resolved(rows, True).values())
    chosen, unknown = r._select_playbooks("look around", ["offensive-graphql"])
    assert [s.name for s in chosen] == ["offensive-graphql"] and unknown == []
    row = next(x for x in r._list_skills()["skills"] if x["name"] == "offensive-graphql")
    assert len(row["description"]) <= 303
    r._playbooks = list(_resolved(rows, False).values())
    assert r._select_playbooks("look around", ["offensive-graphql"])[1] == ["offensive-graphql"]
