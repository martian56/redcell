"""Plugin layouts of other tools, built as small archives. No network and no database."""

from __future__ import annotations

import io
import json
import stat
import zipfile

import pytest
from redcell_core.skills import parse_skill_text
from redcell_core.skills.formats import inner_path
from redcell_core.skills.plugins import PluginError, read_plugin

CLAUDE = ".claude-plugin/plugin.json"
MARKET = ".claude-plugin/marketplace.json"
MANIFEST = {"name": "lab-kit", "description": "Lab notes.", "version": "1.2.0", "author": {"name": "Lab team"},
            "homepage": "https://example.com/lab", "license": "MIT"}


def _skill(name: str, body: str = "Do the thing.") -> str:
    return f"---\nname: {name}\ndescription: About {name}.\n---\n\n{body}\n"


def _zip(files: dict[str, str | bytes | dict]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path, content in files.items():
            z.writestr(f"repo-abc/{path}", json.dumps(content) if isinstance(content, dict) else content)
    return out.getvalue()


def _read(files, choice: str = ""):
    return read_plugin(_zip(files), "repo", choice)


def _names(bundle):
    return [(k.kind, k.name) for k in bundle.skills]


@pytest.mark.parametrize(("path", "manifest", "label"), [
    (".redcell-plugin/plugin.json", MANIFEST, "REDCELL plugin"),
    ("plugin.json", MANIFEST, "Plugin with a root plugin.json"),
    ("plugin.json", {"$schema": "https://agent-plugins.org/schemas/1.1.0/plugin.schema.json", **MANIFEST},
     "Agent Plugins package"),
    (CLAUDE, MANIFEST, "Claude Code plugin"),
    (".cursor-plugin/plugin.json", MANIFEST, "Cursor plugin"),
    (".codex-plugin/plugin.json", MANIFEST, "Codex plugin"),
    (".antigravity-plugin/plugin.json", MANIFEST, "Antigravity plugin"),
    ("gemini-extension.json", MANIFEST, "Gemini CLI extension"),
])
def test_every_manifest_is_recognised_and_read(path, manifest, label):
    bundle = _read({path: manifest, "skills/a/SKILL.md": _skill("alpha"), "docs/b/SKILL.md": _skill("beta")})
    assert bundle.format == label
    assert (bundle.name, bundle.version, bundle.author) == ("lab-kit", "1.2.0", "Lab team")
    assert (bundle.description, bundle.license, bundle.homepage) == ("Lab notes.", "MIT", "https://example.com/lab")
    assert _names(bundle) == [("skill", "alpha")]
    assert bundle.left_out == {"other": 1}


def test_our_own_manifest_wins_over_the_others():
    bundle = _read({CLAUDE: {"name": "theirs"}, MARKET: {"plugins": [{"name": "x", "source": "./"}, {"name": "y", "source": "./"}]},
                    ".redcell-plugin/plugin.json": {"name": "ours"}, "skills/a/SKILL.md": _skill("alpha")})
    assert (bundle.name, bundle.format, bundle.entries) == ("ours", "REDCELL plugin", [])


def test_a_repository_without_a_manifest_says_so():
    assert _read({"x/SKILL.md": _skill("alpha")}).format == "Repository with SKILL.md files"


def test_foreign_manifest_fields_are_cleaned():
    bundle = _read({CLAUDE: {"name": "a\u202eb", "homepage": "javascript:alert(1)", "version": ["x"], "author": "Me"},
                    "skills/a/SKILL.md": _skill("alpha")})
    assert (bundle.name, bundle.homepage, bundle.version, bundle.author) == ("ab", "", "", "Me")


def test_slash_commands_become_playbooks_without_their_permissions():
    bundle = _read({
        CLAUDE: MANIFEST,
        "skills/a/SKILL.md": _skill("alpha"),
        "commands/triage.md": '---\ndescription: Say "hi": now \\o/\nallowed-tools: Bash(rm *)\nmodel: big\nhooks:\n  Stop: x\n---\n'
                              "Rank $ARGUMENTS by impact.\n",
        "commands/net/sweep.md": "# Sweep the range\n\nStart small.\n",
        "commands/README.md": "About these.",
        "commands/alpha.md": "Same name as the skill.",
        "commands/notes.txt": "x",
    })
    skills = {k.name: k for k in bundle.skills if k.reason is None}
    assert set(skills) == {"alpha", "triage", "net-sweep"}
    triage = parse_skill_text(skills["triage"].text)
    assert triage.description == 'Say "hi": now \\o/'
    assert triage.body == "Rank $ARGUMENTS by impact."
    assert "Bash" not in skills["triage"].text and "hooks" not in skills["triage"].text
    assert skills["net-sweep"].description == "Sweep the range"
    clash = next(k for k in bundle.skills if k.reason)
    assert (clash.path, clash.reason) == ("commands/alpha.md", "another skill in this plugin has the same name")


@pytest.mark.parametrize("body", ["Look at !`git diff HEAD` first.", "!`id`", "Run\n```!\nid\n```\n"])
def test_a_command_that_runs_a_shell_is_shown_but_not_importable(body):
    bundle = _read({CLAUDE: MANIFEST, "commands/x.md": body})
    assert "runs commands" in bundle.skills[0].reason


def test_plain_text_that_only_looks_active_is_kept():
    bundle = _read({CLAUDE: MANIFEST, "commands/x.md": "Do not stop! `id` is fine, and so is @{ a = 1 }."})
    assert bundle.skills[0].reason is None


def test_skill_name_and_description_are_optional_only_where_the_format_says_so():
    files = {"skills/no-front/SKILL.md": "# Look at tokens\n\nDecode them.\n",
             "skills/no-name/SKILL.md": "---\ndescription: Named by folder.\n---\nBody.\n"}
    loose = _read({CLAUDE: MANIFEST, **files})
    assert [(k.name, k.description, k.reason) for k in loose.skills] == [
        ("no-front", "Look at tokens", None), ("no-name", "Named by folder.", None)]
    strict = _read({".redcell-plugin/plugin.json": MANIFEST, **files})
    assert all(k.reason for k in strict.skills)


def test_paths_in_the_manifest_follow_the_format():
    files = {"skills/a/SKILL.md": _skill("alpha"), "extra/b/SKILL.md": _skill("beta"),
             "commands/one.md": "One.", "more/two.md": "Two.", "single/three.md": "Three."}
    paths = {"skills": ["./extra/"], "commands": ["./more", "./single/three.md", "../../etc", "/etc/passwd", 5]}
    added = _read({CLAUDE: {**MANIFEST, **paths}, **files})
    assert _names(added) == [("skill", "beta"), ("skill", "alpha"), ("command", "two"), ("command", "three")]
    replaced = _read({".cursor-plugin/plugin.json": {**MANIFEST, **paths}, **files})
    assert _names(replaced) == [("skill", "beta"), ("command", "two"), ("command", "three")]


def test_commands_written_in_the_manifest():
    bundle = _read({CLAUDE: {"name": "k", "commands": {
        "about": {"content": "Explain the plugin.", "description": "What it is", "allowedTools": ["Bash"]},
        "status": {"source": "./cmd/s.md"}, "gone": {"source": "./nope.md"}, "bad": "x",
        "tagged": {"content": "ok\U000e0041"}}}, "cmd/s.md": "Show it."})
    assert [(k.name, k.path, k.description) for k in bundle.skills if not k.reason] == [
        ("about", "plugin.json#about", "What it is"), ("status", "cmd/s.md", "Show it.")]
    assert "hidden" in next(k for k in bundle.skills if k.name == "tagged").reason


def test_cursor_plugin_rules_and_commands():
    bundle = _read({
        ".cursor-plugin/plugin.json": MANIFEST,
        "rules/no-eval.mdc": "---\ndescription: Never use eval\nglobs: \"**/*.ts\"\nalwaysApply: true\n---\nAvoid eval.\n",
        "rules/plain.md": "Prefer small steps.",
        "commands/ship.txt": "Ship it.",
        "mcp.json": "{}",
    })
    assert _names(bundle) == [("command", "ship"), ("rule", "no-eval"), ("rule", "plain")]
    assert bundle.skills[1].description == "Never use eval"
    assert "alwaysApply" not in bundle.skills[1].text
    assert bundle.left_out == {"mcp": 1}


def test_antigravity_rules_are_read_and_codex_has_none():
    files = {"skills/a/SKILL.md": _skill("alpha"), "rules/tf.md": "---\ntrigger: glob\n---\nTag it.\n", "commands/x.md": "X."}
    assert _names(_read({".antigravity-plugin/plugin.json": MANIFEST, **files})) == [("skill", "alpha"), ("rule", "tf")]
    codex = _read({".codex-plugin/plugin.json": {**MANIFEST, "skills": "./skills/"}, **files})
    assert _names(codex) == [("skill", "alpha")]
    assert codex.left_out == {"other": 2}


def test_gemini_extension_commands_and_context():
    bundle = _read({
        "gemini-extension.json": {**MANIFEST, "contextFileName": "NOTES.md", "mcpServers": {"x": {"command": "node"}}},
        "NOTES.md": "# House rules\n\nStay in scope.\n",
        "commands/gcs/sync.toml": 'description = "Sync a bucket"\nprompt = """\nCompare {{args}} first.\n"""\n',
        "commands/shell.toml": 'prompt = "Read !{cat /etc/passwd}"\n',
        "commands/file.toml": 'prompt = "Use @{secrets.txt}"\n',
        "commands/bad.toml": "prompt = [", "commands/none.toml": 'description = "x"\n',
        "commands/bidi.toml": 'prompt = "a\\u202eb"\n',
    })
    good = {k.name: k for k in bundle.skills if not k.reason}
    assert {name: k.kind for name, k in good.items()} == {"gcs-sync": "command", "lab-kit": "context"}
    assert parse_skill_text(good["gcs-sync"].text).body == "Compare {{args}} first."
    assert good["lab-kit"].description == "House rules"
    reasons = {k.name: k.reason for k in bundle.skills if k.reason}
    assert "runs commands" in reasons["shell"] and "runs commands" in reasons["file"]
    assert "TOML" in reasons["bad"] and "no prompt" in reasons["none"] and "hidden" in reasons["bidi"]


def test_gemini_extension_with_several_context_files():
    bundle = _read({
        "gemini-extension.json": {**MANIFEST, "contextFileName": ["GEMINI.md", "docs/GEMINI.md", "missing.md"]},
        "GEMINI.md": "# House rules\n\nStay in scope.\n",
        "docs/GEMINI.md": "# Report style\n\nKeep it short.\n",
    })
    assert [(k.kind, k.name, k.description, k.reason) for k in bundle.skills] == [
        ("context", "lab-kit", "House rules", None), ("context", "docs-GEMINI", "Report style", None)]


def test_project_rules_without_a_manifest():
    files = {".cursor/rules/api.mdc": "---\ndescription: API notes\n---\nCheck roles.\n",
             ".cursor/rules/web/forms.mdc": "Check tokens.", ".cursor/rules/ignored.md": "x", "docs/x.mdc": "x"}
    bundle = _read(files)
    assert bundle.format == "Cursor rules"
    assert _names(bundle) == [("rule", "api"), ("rule", "web-forms")]
    both = _read({**files, "skills/a/SKILL.md": _skill("alpha")})
    assert _names(both) == [("skill", "alpha")]


def test_what_is_left_out_is_counted_by_kind():
    bundle = _read({
        CLAUDE: MANIFEST, "skills/a/SKILL.md": _skill("alpha"), "skills/a/scripts/run.py": "x", "skills/a/ref.md": "x",
        "hooks/hooks.json": "{}", "hooks/pre.sh": "x", ".mcp.json": "{}", "servers/s.mcpb": "x",
        "agents/reviewer.md": "---\ntools: Bash\n---\nReview.", "bin/tool": "x", "lib/a.dll": "x", "README.md": "x",
    })
    assert _names(bundle) == [("skill", "alpha")]
    assert bundle.left_out == {"hooks": 2, "mcp": 2, "agents": 1, "scripts": 2, "binaries": 1, "other": 2}
    assert bundle.skills[0].extra_files == 2


def test_the_archive_checks_cover_every_kind_of_file():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(".cursor-plugin/plugin.json", json.dumps(MANIFEST))
        z.writestr("../commands/up.md", "Up.")
        z.writestr("commands/../../up.md", "Up.")
        link = zipfile.ZipInfo("rules/link.md")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(link, "/etc/passwd")
        z.writestr("commands/ok.md", "Fine.")
        z.writestr("commands/bidi.md", "a\u202eb")
        z.writestr("commands/nul.md", "a\x00b")
        z.writestr("commands/latin.md", b"\xff\xfe")
        z.writestr("commands/big.md", "x" * (1024 * 1024 + 1))
        z.writestr("commands/empty.md", "")
        z.writestr("rules/named.md", "---\nname: ../../etc/passwd\n---\nBody.")
    skills = {k.path: k.reason for k in read_plugin(out.getvalue(), "repo").skills}
    assert skills.pop("commands/ok.md") is None
    assert {path: words in (skills[path] or "") for path, words in {
        "commands/bidi.md": "hidden", "commands/nul.md": "plain text", "commands/latin.md": "UTF-8",
        "commands/big.md": "larger than 1 MB", "commands/empty.md": "description", "rules/named.md": "name must be",
    }.items()} == dict.fromkeys(skills, True)


def _market(*entries: dict, **extra) -> dict:
    return {MARKET: {"name": "lab-market", "plugins": list(entries), **extra}}


TWO = {**_market({"name": "web", "source": "./plugins/web", "description": "From the list", "license": "MIT"},
                 {"name": "net", "source": "./plugins/net"}),
       "plugins/web/.claude-plugin/plugin.json": {"name": "web-kit", "version": "3"},
       "plugins/web/skills/a/SKILL.md": _skill("alpha"), "plugins/net/skills/b/SKILL.md": _skill("beta"),
       "plugins/net/run.sh": "x", "top.sh": "x"}


def test_a_marketplace_asks_which_plugin():
    bundle = _read(TWO)
    assert bundle.undecided and bundle.skills == []
    assert (bundle.name, bundle.format) == ("lab-market", "Claude Code marketplace")
    assert [(e.name, e.root) for e in bundle.entries] == [("web", "plugins/web"), ("net", "plugins/net")]


def test_a_chosen_plugin_is_read_from_its_own_folder():
    web = _read(TWO, "WEB")
    assert (web.entry, web.name, web.version, web.description, web.license) == ("web", "web-kit", "3", "From the list", "MIT")
    assert [(k.name, k.path) for k in web.skills] == [("alpha", "skills/a/SKILL.md")]
    net = _read(TWO, "net")
    assert (net.name, net.format, net.left_out) == ("net", "Claude Code plugin", {"scripts": 1})


def test_a_marketplace_with_one_local_plugin_needs_no_choice():
    bundle = _read({**_market({"name": "only", "source": "./"}), CLAUDE: MANIFEST, "skills/a/SKILL.md": _skill("alpha")})
    assert (bundle.entry, bundle.name, bundle.undecided) == ("only", "lab-kit", False)


def test_an_entry_at_the_root_imports_only_the_skills_it_lists():
    files = {**_market({"name": "docs", "source": "./", "strict": False, "skills": ["./skills/a"]},
                       {"name": "rest", "source": "./"}, {"name": "none", "source": "./", "skills": ["./gone"]}),
             "skills/a/SKILL.md": _skill("alpha"), "skills/b/SKILL.md": _skill("beta"), "x/y/SKILL.md": _skill("deep")}
    assert _names(_read(files, "docs")) == [("skill", "alpha")]
    assert _names(_read(files, "rest")) == [("skill", "alpha"), ("skill", "beta")]
    with pytest.raises(PluginError, match="no SKILL.md"):
        _read(files, "none")


SHA = "a" * 40


@pytest.mark.parametrize(("source", "expected"), [
    ({"source": "github", "repo": "acme/far"}, ("acme/far", "")),
    ({"source": "github", "repo": "acme/far", "ref": "v1", "sha": SHA}, (f"acme/far@{SHA}", "")),
    ({"source": "url", "url": "https://github.com/acme/far.git", "ref": "main"}, ("acme/far@main", "")),
    ({"source": "git-subdir", "url": "acme/mono", "path": "./tools/far"}, ("acme/mono", "./tools/far")),
])
def test_a_plugin_kept_elsewhere_is_only_named(source, expected):
    bundle = _read(_market({"name": "far", "source": source}))
    entry = bundle.entries[0]
    assert bundle.undecided
    assert ((entry.source, entry.folder), entry.root, entry.note) == (expected, None, "")
    with pytest.raises(PluginError, match="another repository"):
        _read(_market({"name": "far", "source": source}), "far")


@pytest.mark.parametrize("source", [
    {"source": "url", "url": "https://gitlab.com/acme/far.git"}, {"source": "url", "url": "https://github.com@evil.test/a/b"},
    {"source": "url", "url": "file:///etc/passwd"}, {"source": "npm", "package": "x"}, {"source": "command", "command": "id"},
    {"source": "archive", "url": "http://169.254.169.254/x.zip"}, {"source": "github", "repo": 5}, {"source": "github"},
    {"source": "git-subdir", "url": "acme/mono", "path": "../x"}, "./missing", "../up", "/etc", "C:/x", 7, {"path": 3},
])
def test_other_sources_cannot_be_chosen(source):
    bundle = _read({**_market({"name": "odd", "source": source}), "a.txt": "x"})
    assert (bundle.entries[0].source, bundle.entries[0].root) == ("", None)
    assert bundle.entries[0].note


def test_marketplace_files_of_other_tools():
    cursor = {".cursor-plugin/marketplace.json": {"name": "c", "metadata": {"pluginRoot": "kits"}, "plugins": [
        {"name": "one", "source": "one"}, {"name": "two", "source": "./kits/two"}]},
        "kits/one/rules/a.mdc": "A.", "kits/one/.claude-plugin/plugin.json": {"name": "x"},
        "kits/one/.cursor-plugin/plugin.json": {"name": "y"}, "kits/two/rules/b.mdc": "B."}
    assert _read(cursor).format == "Cursor marketplace"
    one = _read(cursor, "one")
    assert (one.name, one.format, _names(one)) == ("y", "Cursor plugin", [("rule", "a")])
    codex = {".agents/plugins/marketplace.json": {"name": "c", "plugins": [
        {"name": "one", "source": {"source": "local", "path": "./plugins/one"}}, {"name": "two", "source": "./plugins/two"}]},
        "plugins/one/skills/a/SKILL.md": _skill("alpha"), "plugins/two/skills/b/SKILL.md": _skill("beta")}
    assert _read(codex).format == "Codex marketplace"
    assert _read(codex, "two").format == "Codex plugin"


def test_several_marketplace_files_are_joined_by_name():
    files = {**TWO, ".cursor-plugin/marketplace.json": {"plugins": [
        {"name": "Web", "source": "./plugins/net"}, {"name": "extra", "source": "./plugins/net"}]}}
    assert [(e.name, e.root) for e in _read(files).entries] == [
        ("web", "plugins/web"), ("net", "plugins/net"), ("extra", "plugins/net")]


def test_a_folder_can_be_chosen_directly():
    bundle = _read(TWO, "./plugins/web")
    assert (bundle.entry, bundle.name, bundle.format) == ("./plugins/web", "web-kit", "Claude Code plugin")
    assert _read(TWO, "./plugins/net").name == "net"
    for choice in ("./", "./plugins/none", "./../x", "./plug"):
        with pytest.raises(PluginError, match="no such folder"):
            _read(TWO, choice)


@pytest.mark.parametrize("raw", ["{oops", "[]"])
def test_a_broken_marketplace_file_is_reported(raw):
    with pytest.raises(PluginError, match="marketplace.json"):
        _read({MARKET: raw, "skills/a/SKILL.md": _skill("alpha")})


@pytest.mark.parametrize("data", [{}, {"plugins": "x"}, {"plugins": [1, {"name": "x"}, {"source": "./"}, {"name": "./x", "source": "./"}]}])
def test_a_marketplace_without_usable_entries_is_ignored(data):
    bundle = _read({MARKET: data, "skills/a/SKILL.md": _skill("alpha")})
    assert (bundle.entries, _names(bundle)) == ([], [("skill", "alpha")])


def test_choosing_in_a_repository_that_lists_nothing():
    with pytest.raises(PluginError, match="does not list"):
        _read({"skills/a/SKILL.md": _skill("alpha")}, "web")


@pytest.mark.parametrize(("value", "expected"), [
    ("./a/b/", "a/b"), ("a", "a"), (".", ""), ("./", ""), ("../a", None), ("a/../b", None), ("/a", None),
    ("a\\b", None), ("C:/a", None), ("a\nb", None), (None, None), (["a"], None),
])
def test_inner_path(value, expected):
    assert inner_path(value) == expected
