"""Read a plugin (a bundle of skills) from a zip archive held in memory."""

from __future__ import annotations

import hashlib
import io
import json
import re
import stat
import tomllib
import zipfile
import zlib
from dataclasses import dataclass, field

from .formats import (
    MANIFEST_PATHS,
    MARKETPLACES,
    REDCELL,
    Component,
    Entry,
    Format,
    PluginError,
    ReadJson,
    components,
    detect,
    inner_path,
    is_skill,
    left_out,
    marketplace,
    under,
)
from .loader import SkillError, parse_skill_text, split_frontmatter
from .overlay import MAX_SKILL_BYTES, normalize_text, skill_slug, validate_custom_skill

MAX_ARCHIVE_BYTES = 25 * 1024 * 1024
MAX_UNPACKED_BYTES = 200 * 1024 * 1024
MAX_FILES = 10_000
MAX_SKILLS = 1000
MAX_SKILL_TEXT_BYTES = 16 * 1024 * 1024
MAX_MANIFEST_BYTES = 64 * 1024
MAX_MARKETPLACE_BYTES = 2 * 1024 * 1024
MAX_PATH_CHARS = 500
_CENTRAL_ENTRY = b"PK\x01\x02"
_HIDDEN_TEXT = re.compile("[\u202a-\u202e\u2066-\u2069\U000e0000-\U000e007f]")
_ACTIVE_MARKDOWN = re.compile(r"(?m)(?:^|\s)!`[^`\n]+`|^```!")
_ACTIVE_TOML = re.compile(r"[!@]\{")
_READ_ERRORS = (zipfile.BadZipFile, zlib.error, RuntimeError, NotImplementedError, EOFError, OSError, ValueError)


@dataclass
class PluginSkill:
    """One instruction file found in a plugin; `reason` says why it cannot be installed."""

    name: str
    path: str
    kind: str = "skill"
    description: str = ""
    size: int = 0
    text: str = ""
    extra_files: int = 0
    reason: str | None = None

    @property
    def slug(self) -> str:
        return skill_slug(self.name)


@dataclass
class PluginBundle:
    """A plugin's manifest fields and the skills found in it, or the plugins a marketplace lists."""

    name: str
    version: str = ""
    description: str = ""
    author: str = ""
    license: str = ""
    homepage: str = ""
    skills: list[PluginSkill] = field(default_factory=list)
    format: str = ""
    entry: str = ""
    entries: list[Entry] = field(default_factory=list)
    left_out: dict[str, int] = field(default_factory=dict)

    @property
    def undecided(self) -> bool:
        return bool(self.entries) and not self.entry


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def archive_digest(data: bytes) -> str:
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


def clean_text(value: object, limit: int) -> str:
    """One printable line of at most `limit` characters, or an empty string for non-text."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        return ""
    flat = " ".join(value[: limit * 4].split())
    return "".join(ch for ch in flat if ch.isprintable())[:limit].strip()


def _safe_path(info: zipfile.ZipInfo) -> str | None:
    if info.is_dir() or stat.S_ISLNK(info.external_attr >> 16):
        return None
    path = info.filename.replace("\\", "/")
    if len(path) > MAX_PATH_CHARS or not path.isprintable() or path.startswith("/"):
        return None
    parts = path.split("/")
    if ":" in parts[0] or any(part in ("", ".", "..") for part in parts):
        return None
    if parts[0] == "__MACOSX" or parts[-1] == ".DS_Store":
        return None
    return path


def _members(archive: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    infos = archive.infolist()
    if len(infos) > MAX_FILES:
        raise PluginError(f"the archive holds more than {MAX_FILES} files")
    if sum(info.file_size for info in infos) > MAX_UNPACKED_BYTES:
        raise PluginError(f"the archive unpacks to more than {MAX_UNPACKED_BYTES // (1024 * 1024)} MB")
    files: dict[str, zipfile.ZipInfo] = {}
    for info in infos:
        path = _safe_path(info)
        if path is not None:
            files.setdefault(path, info)
    tops = {path.split("/", 1)[0] for path in files}
    if len(tops) == 1 and all("/" in path for path in files):
        files = {path.split("/", 1)[1]: info for path, info in files.items()}
    return files


def _read(archive: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes:
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise PluginError("uses a compression method that is not supported")
    if info.flag_bits & 0x1:
        raise PluginError("is encrypted")
    try:
        with archive.open(info) as handle:
            return handle.read(limit + 1)
    except _READ_ERRORS as exc:
        raise PluginError("could not be unpacked") from exc


def _json_reader(archive: zipfile.ZipFile, files: dict[str, zipfile.ZipInfo]) -> ReadJson:
    def read_json(path: str) -> dict:
        limit = MAX_MARKETPLACE_BYTES if path in MARKETPLACES else MAX_MANIFEST_BYTES
        try:
            raw = _read(archive, files[path], limit)
        except PluginError as exc:
            raise PluginError(f"{path} {exc}") from exc
        if len(raw) > limit:
            raise PluginError(f"{path} is larger than {limit // 1024} KB")
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except (ValueError, RecursionError) as exc:
            raise PluginError(f"{path} is not valid JSON") from exc
        if not isinstance(data, dict):
            raise PluginError(f"{path} must hold a JSON object")
        return data

    return read_json


def _homepage(value: object) -> str:
    text = clean_text(value, 300)
    return text if re.match(r"^https?://[^\s]+$", text) else ""


def _folder(path: str) -> str:
    return path.rpartition("/")[0]


def _extra_files(files: dict[str, zipfile.ZipInfo], used: set[str]) -> dict[str, int]:
    counts = {_folder(path): 0 for path in used if is_skill(path)}
    for path in files:
        if is_skill(path) or path in MANIFEST_PATHS or path in used:
            continue
        folder = _folder(path)
        while folder not in counts and folder:
            folder = _folder(folder)
        if folder in counts:
            counts[folder] += 1
    return counts


def _first_line(body: str) -> str:
    return next((line for line in (raw.strip(" \t#*_>-") for raw in body.splitlines()) if line), "")


def _compose(name: str, description: str, body: str) -> str:
    quoted = description.replace("\\", "\\\\").replace('"', '\\"')
    return f'---\nname: {name}\ndescription: "{quoted}"\n---\n\n{body}\n'


def _from_toml(text: str) -> tuple[dict[str, object], str]:
    try:
        data = tomllib.loads(text)
    except (ValueError, RecursionError) as exc:
        raise SkillError("the file is not valid TOML") from exc
    prompt = data.get("prompt")
    if not isinstance(prompt, str):
        raise SkillError("the file has no prompt")
    return {"description": data.get("description")}, normalize_text(prompt).strip()


def _convert(skill: PluginSkill, component: Component, text: str, fallback: str) -> str:
    """Write a command, rule or context file as a playbook. Only its name, description and text are kept."""
    toml = component.path.lower().endswith(".toml")
    fields, body = _from_toml(text) if toml else split_frontmatter(text)
    skill.name = clean_text(fields.get("name"), 200) or component.name or fallback
    skill.description = clean_text(fields.get("description") or component.description or _first_line(body), 2000)
    if component.kind == "command" and (_ACTIVE_TOML if toml else _ACTIVE_MARKDOWN).search(body):
        raise SkillError("it runs commands or loads files when it is used, so it is not plain instructions")
    return _compose(skill.name, skill.description, body)


def _read_skill(archive: zipfile.ZipFile, info: zipfile.ZipInfo | None, component: Component, fallback: str,
                layout: Format) -> PluginSkill:
    data = (component.text or "").encode("utf-8", errors="replace")
    skill = PluginSkill(name=component.name or fallback, path=component.path, kind=component.kind,
                        size=info.file_size if info else len(data))
    try:
        raw = _read(archive, info, MAX_SKILL_BYTES) if info else data
    except PluginError as exc:
        skill.reason = f"the file {exc}"
        return skill
    too_large = len(raw) > MAX_SKILL_BYTES
    try:
        text = normalize_text(raw.decode("utf-8-sig", errors="ignore" if too_large else "strict"))
    except UnicodeDecodeError:
        skill.reason = "the file is not UTF-8 text"
        return skill
    if "\x00" in text:
        skill.reason = "the file is not plain text"
        return skill
    try:
        if component.kind != "skill":
            text = text if too_large else _convert(skill, component, text, fallback)
        elif layout.metadata_optional and not too_large:
            fields, body = split_frontmatter(text)
            if body and not (fields.get("name") and fields.get("description")):
                text = _compose(clean_text(fields.get("name"), 200) or fallback,
                                clean_text(fields.get("description") or _first_line(body), 2000), body)
        if component.kind == "skill" or not too_large:
            parsed = parse_skill_text(text)
            skill.name = clean_text(parsed.name, 200) or fallback
            skill.description = clean_text(parsed.description, 2000)
            if not too_large:
                validate_custom_skill(parsed.name, text)
    except SkillError as exc:
        skill.reason = str(exc)
    if too_large:
        skill.reason = f"playbook is larger than {MAX_SKILL_BYTES // (1024 * 1024)} MB"
        return skill
    skill.text = text
    skill.size = len(raw)
    if skill.reason is None and _HIDDEN_TEXT.search(text):
        skill.reason = "the text holds hidden control characters"
    return skill


def _choose(files: dict[str, zipfile.ZipInfo], bundle: PluginBundle, choice: str) -> Entry | None:
    """The entry to import, or None when the operator has to pick one first."""
    if choice.startswith("./"):
        folder = inner_path(choice)
        if not folder or not under(files, folder):
            raise PluginError("the repository has no such folder")
        return Entry(name=choice, root=folder)
    entry = next((e for e in bundle.entries if e.name.lower() == choice.lower()), None)
    if choice and entry is None:
        raise PluginError(f"the repository does not list a plugin named {clean_text(choice, 100)}")
    if entry is None and len(bundle.entries) == 1 and bundle.entries[0].root is not None:
        entry = bundle.entries[0]
    if entry is not None and entry.root is None:
        raise PluginError(entry.note or f"{entry.name} is kept in another repository, {entry.source}")
    return entry


def read_plugin(data: bytes, default_name: str, choice: str = "") -> PluginBundle:
    """Read the manifest and every instruction file of a plugin, without writing anything to disk.

    `choice` names a plugin of a marketplace, or a folder when it starts with "./". Without one, a
    marketplace that lists several plugins comes back with `entries` and no skills.
    """
    if len(data) > MAX_ARCHIVE_BYTES:
        raise PluginError(f"the archive is larger than {MAX_ARCHIVE_BYTES // (1024 * 1024)} MB")
    if data.count(_CENTRAL_ENTRY) > MAX_FILES * 2:
        raise PluginError(f"the archive holds more than {MAX_FILES} files")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except _READ_ERRORS as exc:
        raise PluginError("the file is not a zip archive that can be read") from exc
    with archive:
        files = _members(archive)
        bundle = PluginBundle(name=clean_text(default_name, 100) or "plugin")
        by_folder = choice.startswith("./")
        if not by_folder and (choice or REDCELL.manifest not in files):
            listed = marketplace(files, _json_reader(archive, files))
            if listed is not None:
                title, layout, bundle.entries = listed
        entry = _choose(files, bundle, choice) if choice or bundle.entries else None
        if bundle.entries and entry is None:
            bundle.name = clean_text(title, 100) or bundle.name
            bundle.format = layout.label.replace("plugin", "marketplace")
            return bundle

        if entry is not None:
            bundle.entry = entry.name
            bundle.name = clean_text(entry.root.rpartition("/")[2] if by_folder else entry.name, 100) or bundle.name
            if entry.root:
                files = {path[len(entry.root) + 1:]: files[path] for path in under(files, entry.root)}
        listing = None if by_folder else entry
        layout, manifest = detect(files, _json_reader(archive, files), listing.layout if listing else None)
        found = components(layout, files, manifest, listing)
        if not found:
            raise PluginError("no SKILL.md file was found, and no commands or rules in a supported plugin layout")
        if len(found) > MAX_SKILLS:
            raise PluginError(f"the plugin holds more than {MAX_SKILLS} skills")

        fields = {**(listing.fields if listing else {}), **{k: v for k, v in manifest.items() if v}}
        author = fields.get("author")
        bundle.format = layout.label
        bundle.name = clean_text(manifest.get("name"), 100) or bundle.name
        bundle.version = clean_text(fields.get("version"), 50)
        bundle.description = clean_text(fields.get("description"), 500)
        bundle.author = clean_text(author.get("name") if isinstance(author, dict) else author, 100)
        bundle.license = clean_text(fields.get("license"), 100)
        bundle.homepage = _homepage(fields.get("homepage"))
        used = {component.path for component in found}
        bundle.left_out = left_out(files, used)
        extras = _extra_files(files, used)
        seen: set[str] = set()
        total = 0
        for component in found:
            folder = _folder(component.path)
            fallback = clean_text(folder.rpartition("/")[2], 80) if component.kind == "skill" else ""
            skill = _read_skill(archive, files.get(component.path), component, fallback or bundle.name, layout)
            total += len(skill.text)
            if total > MAX_SKILL_TEXT_BYTES:
                raise PluginError("the skills hold more text than can be imported at once")
            if component.kind == "skill":
                skill.extra_files = extras.get(folder, 0)
            if skill.reason is None:
                if skill.slug in seen:
                    skill.reason = "another skill in this plugin has the same name"
                seen.add(skill.slug)
            bundle.skills.append(skill)
    return bundle
