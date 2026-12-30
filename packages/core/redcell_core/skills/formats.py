"""Recognise plugin layouts and list the instruction files in them. Works on paths and parsed JSON only."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field

MAX_ENTRIES = 2000
_STANDARD_SCHEMA = "https://agent-plugins.org/schemas/"
_MARKDOWN = (".md", ".mdc", ".markdown")


class PluginError(ValueError):
    """An archive that cannot be read as a plugin."""


@dataclass(frozen=True)
class Format:
    """A plugin layout: where its manifest is and which folders hold instruction files."""

    label: str
    manifest: str = ""
    commands: tuple[str, ...] = ()
    rules: tuple[str, ...] = ()
    context: str = ""
    adds_skill_folders: bool = False
    metadata_optional: bool = False


REDCELL = Format("REDCELL plugin", ".redcell-plugin/plugin.json")
ROOT = Format("Plugin with a root plugin.json", "plugin.json")
CLAUDE = Format("Claude Code plugin", ".claude-plugin/plugin.json", commands=(".md",),
                adds_skill_folders=True, metadata_optional=True)
CURSOR = Format("Cursor plugin", ".cursor-plugin/plugin.json", commands=(*_MARKDOWN, ".txt"), rules=_MARKDOWN)
CODEX = Format("Codex plugin", ".codex-plugin/plugin.json")
ANTIGRAVITY = Format("Antigravity plugin", ".antigravity-plugin/plugin.json", rules=(".md",),
                     adds_skill_folders=True)
STANDARD = Format("Agent Plugins package", "plugin.json")
GEMINI = Format("Gemini CLI extension", "gemini-extension.json", commands=(".toml",), context="GEMINI.md")
CURSOR_RULES = Format("Cursor rules")
SKILLS = Format("Repository with SKILL.md files")

_FOREIGN = (CLAUDE, CURSOR, CODEX, ANTIGRAVITY, STANDARD, GEMINI)
MANIFEST_PATHS = frozenset(f.manifest for f in (REDCELL, ROOT, *_FOREIGN))
MARKETPLACES = {
    ".claude-plugin/marketplace.json": CLAUDE,
    ".cursor-plugin/marketplace.json": CURSOR,
    ".agents/plugins/marketplace.json": CODEX,
}

ReadJson = Callable[[str], dict]


@dataclass(frozen=True)
class Component:
    """An instruction file, or text written inside the manifest."""

    kind: str
    path: str
    name: str = ""
    text: str | None = None
    description: str = ""


@dataclass
class Entry:
    """One plugin a marketplace lists. `root` is its folder here, `source` a GitHub repository to preview."""

    name: str
    fields: dict = field(default_factory=dict)
    layout: Format = CLAUDE
    root: str | None = None
    source: str = ""
    folder: str = ""
    note: str = ""


def inner_path(value: object) -> str | None:
    """A manifest path relative to its root, "" for the root itself, or None when it leaves it."""
    if not isinstance(value, str) or len(value) > 500 or not value.isprintable() or "\\" in value:
        return None
    if value.startswith("/") or ":" in value:
        return None
    parts = [part for part in value.split("/") if part not in ("", ".")]
    return None if ".." in parts else "/".join(parts)


def under(files: Iterable[str], folder: str) -> list[str]:
    return [path for path in files if not folder or path.startswith(folder + "/")]


def is_skill(path: str) -> bool:
    return path.rpartition("/")[2].lower() == "skill.md"


def detect(files: Collection[str], read_json: ReadJson, hint: Format | None = None) -> tuple[Format, dict]:
    """The layout of a plugin folder and its manifest. `hint` is the layout of the list that named it."""
    if REDCELL.manifest in files:
        return REDCELL, read_json(REDCELL.manifest)
    root = read_json(ROOT.manifest) if ROOT.manifest in files else None
    standard = root is not None and str(root.get("$schema", "")).startswith(_STANDARD_SCHEMA)
    if root is not None and not standard:
        return ROOT, root
    for layout in ((hint, *_FOREIGN) if hint else _FOREIGN):
        if layout is STANDARD:
            if standard:
                return STANDARD, root or {}
        elif layout.manifest in files:
            return layout, read_json(layout.manifest)
    if hint:
        return hint, {}
    if not any(is_skill(path) for path in files) and _loose_rules(files):
        return CURSOR_RULES, {}
    return SKILLS, {}


def _loose_rules(files: Iterable[str]) -> list[str]:
    return [path for path in files if path.lower().endswith(".mdc") and "rules" in path.split("/")[:-1]]


def _paths(value: object) -> list[str]:
    raw = value if isinstance(value, list) else [value]
    return [path for path in (inner_path(item) for item in raw) if path is not None]


def _declared(key: str, manifest: dict, entry: Entry | None) -> list[object]:
    values = [manifest.get(key), entry.fields.get(key) if entry else None]
    return [value for value in values if value]


def _skill_files(layout: Format, files: Collection[str], manifest: dict, entry: Entry | None) -> list[str]:
    skills = [path for path in files if is_skill(path)]
    folders: list[str] = []
    if layout not in (REDCELL, ROOT, STANDARD, SKILLS):
        folders = [path for value in _declared("skills", manifest, entry) for path in _paths(value)]
        only_listed = entry is not None and entry.root == "" and bool(entry.fields.get("skills"))
        if not folders or (layout.adds_skill_folders and not only_listed):
            folders.append("skills")
    else:
        folders = ["skills"]
    found: list[str] = []
    for folder in folders:
        if folder in skills:
            found.append(folder)
        elif folder:
            found.extend(under(skills, folder))
        else:
            found.extend(path for path in skills if path.count("/") <= 1)
    return found


def _file_name(path: str, folder: str) -> str:
    inner = path[len(folder) + 1:] if folder and path.startswith(folder + "/") else path.rpartition("/")[2]
    stem = inner.rpartition(".")[0] or inner
    return re.sub(r"[^A-Za-z0-9 ._()+-]+", "-", stem.replace("/", "-")).strip(" ._-+()")[:80].strip(" ._-+(")


def _listed_files(kind: str, key: str, suffixes: tuple[str, ...], files: Collection[str], manifest: dict,
                  entry: Entry | None) -> list[Component]:
    found: list[Component] = []
    folders: list[str] = []
    declared = _declared(key, manifest, entry)
    for value in declared:
        if not isinstance(value, dict):
            folders.extend(_paths(value))
            continue
        for name, spec in value.items():
            if not isinstance(spec, dict):
                continue
            about = spec.get("description") if isinstance(spec.get("description"), str) else ""
            source = inner_path(spec.get("source"))
            if source and source in files:
                found.append(Component(kind, source, str(name), description=about))
            elif isinstance(spec.get("content"), str):
                found.append(Component(kind, f"plugin.json#{name}", str(name), spec["content"], about))
    if not declared:
        folders = [key]
    for folder in folders:
        paths = [folder] if folder in files else under(files, folder) if folder else []
        base = folder.rpartition("/")[0] if folder in files else folder
        found.extend(Component(kind, path, _file_name(path, base)) for path in sorted(paths)
                     if path.lower().endswith(suffixes) and not is_skill(path)
                     and not path.rpartition("/")[2].lower().startswith("readme."))
    return found


def components(layout: Format, files: Collection[str], manifest: dict, entry: Entry | None) -> list[Component]:
    """Every instruction file of a plugin, skills first, each path once."""
    found = [Component("skill", path) for path in sorted(_skill_files(layout, files, manifest, entry))]
    if layout.commands:
        found += _listed_files("command", "commands", layout.commands, files, manifest, entry)
    if layout.rules:
        found += _listed_files("rule", "rules", layout.rules, files, manifest, entry)
    if layout is CURSOR_RULES:
        found += [Component("rule", path, _file_name(path, path[:path.rindex("rules/") + 5]))
                  for path in sorted(_loose_rules(files))]
    if layout.context:
        contexts = [path for path in _paths(manifest.get("contextFileName") or layout.context) if path in files]
        # The first one is named after the plugin, so the others need a name of their own.
        found += [Component("context", path, _file_name(f"./{path}", ".") if index else "")
                  for index, path in enumerate(contexts)]
    if not found:
        whole_repository = entry is not None and entry.root == ""
        found = [Component("skill", path) for path in sorted(files)
                 if is_skill(path) and (not whole_repository or "/" not in path)]
    return list({component.path: component for component in reversed(found)}.values())[::-1]


_GITHUB = re.compile(r"^(?:https://github\.com/|git@github\.com:)?([A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}?)(?:\.git)?/?$")
_SHA = re.compile(r"^[0-9a-f]{40}$")
_REF = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._/+-]{0,199}$")


def _outside(entry: Entry, source: dict) -> None:
    kind = source.get("source")
    address = source.get("repo") if kind == "github" else source.get("url")
    match = _GITHUB.fullmatch(address) if isinstance(address, str) else None
    if kind not in ("github", "url", "git-subdir") or not match:
        entry.note = "not kept in a GitHub repository, so it cannot be previewed here"
        return
    folder = inner_path(source.get("path")) if kind == "git-subdir" else ""
    if folder is None:
        entry.note = "its folder is not a valid path"
        return
    sha, ref = source.get("sha"), source.get("ref")
    pin = sha if isinstance(sha, str) and _SHA.fullmatch(sha) else ref
    entry.source = match.group(1)
    if isinstance(pin, str) and _REF.fullmatch(pin):
        entry.source += f"@{pin}"
    entry.folder = f"./{folder}" if folder else ""


def _entry(raw: object, layout: Format, files: Collection[str], base: str) -> Entry | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("name"), str) or not raw.get("source"):
        return None
    entry = Entry(name="".join(ch for ch in raw["name"] if ch.isprintable()).strip()[:100], fields=raw, layout=layout)
    if not entry.name or entry.name.startswith("./"):
        return None
    source = raw["source"]
    if isinstance(source, dict):
        if source.get("source") not in (None, "local"):
            _outside(entry, source)
            return entry
        source = source.get("path")
    path = inner_path(source)
    if path and base and not str(source).startswith("."):
        path = f"{base}/{path}"
    if path is None or not under(files, path):
        entry.note = "its folder is not in this repository"
    else:
        entry.root = path
    return entry


def marketplace(files: Collection[str], read_json: ReadJson) -> tuple[str, Format, list[Entry]] | None:
    """The name, layout and plugins of the marketplace files in a repository. The first use of a name wins."""
    title, first = "", None
    entries: dict[str, Entry] = {}
    for path, layout in MARKETPLACES.items():
        if path not in files:
            continue
        data = read_json(path)
        rows = data.get("plugins")
        meta = data.get("metadata")
        base = inner_path(meta.get("pluginRoot") or "") if isinstance(meta, dict) else ""
        for raw in rows[:MAX_ENTRIES] if isinstance(rows, list) else []:
            entry = _entry(raw, layout, files, base or "")
            if entry is not None and len(entries) < MAX_ENTRIES:
                entries.setdefault(entry.name.lower(), entry)
                first = first or layout
        if first is layout:
            title = data["name"] if isinstance(data.get("name"), str) else ""
    return (title, first, list(entries.values())) if first else None


_SCRIPTS = (".sh", ".bash", ".zsh", ".fish", ".ps1", ".psm1", ".bat", ".cmd", ".py", ".rb", ".pl", ".php", ".lua",
            ".js", ".cjs", ".mjs", ".jsx", ".ts", ".mts", ".cts", ".tsx", ".go", ".rs", ".java", ".c", ".cpp", ".cs")
_BINARIES = (".exe", ".dll", ".so", ".dylib", ".bin", ".jar", ".wasm", ".class", ".o", ".a", ".pyc", ".node",
             ".whl", ".zip", ".gz", ".tgz", ".tar", ".7z", ".msi", ".deb", ".rpm", ".apk", ".dmg")
_SERVERS = (".mcp.json", "mcp.json", "mcp_config.json")


def _left_out_kind(path: str) -> str:
    *folders, name = path.lower().split("/")
    if name in _SERVERS or name.endswith((".mcpb", ".dxt")):
        return "mcp"
    if "hooks" in folders or name == "hooks.json":
        return "hooks"
    if "agents" in folders and name.endswith((*_MARKDOWN, ".toml")):
        return "agents"
    if name.endswith(_BINARIES):
        return "binaries"
    if name.endswith(_SCRIPTS) or ("." not in name and ("bin" in folders or "scripts" in folders)):
        return "scripts"
    return "other"


def left_out(files: Iterable[str], used: Collection[str]) -> dict[str, int]:
    """How many files of a plugin are not imported, by kind."""
    skip = {*used, *MANIFEST_PATHS, *MARKETPLACES}
    counts = Counter(_left_out_kind(path) for path in files if path not in skip)
    return {kind: counts[kind] for kind in ("hooks", "mcp", "agents", "scripts", "binaries", "other") if counts[kind]}
