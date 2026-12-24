"""Read a plugin (a bundle of skills) from a zip archive held in memory."""

from __future__ import annotations

import hashlib
import io
import json
import re
import stat
import zipfile
import zlib
from dataclasses import dataclass, field

from .loader import SkillError, parse_skill_text
from .overlay import MAX_SKILL_BYTES, normalize_text, skill_slug, validate_custom_skill

MAX_ARCHIVE_BYTES = 25 * 1024 * 1024
MAX_UNPACKED_BYTES = 200 * 1024 * 1024
MAX_FILES = 10_000
MAX_SKILLS = 1000
MAX_SKILL_TEXT_BYTES = 16 * 1024 * 1024
MAX_MANIFEST_BYTES = 64 * 1024
MAX_PATH_CHARS = 500
MANIFEST_PATHS = (".redcell-plugin/plugin.json", "plugin.json")
_CENTRAL_ENTRY = b"PK\x01\x02"
_HIDDEN_TEXT = re.compile("[\u202a-\u202e\u2066-\u2069\U000e0000-\U000e007f]")
_READ_ERRORS = (zipfile.BadZipFile, zlib.error, RuntimeError, NotImplementedError, EOFError, OSError, ValueError)


class PluginError(ValueError):
    """An archive that cannot be read as a plugin."""


@dataclass
class PluginSkill:
    """One skill found in a plugin; `reason` says why it cannot be installed."""

    name: str
    path: str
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
    """A plugin's manifest fields and the skills found in it."""

    name: str
    version: str = ""
    description: str = ""
    author: str = ""
    license: str = ""
    homepage: str = ""
    skills: list[PluginSkill] = field(default_factory=list)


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


def _manifest(archive: zipfile.ZipFile, files: dict[str, zipfile.ZipInfo]) -> dict | None:
    path = next((p for p in MANIFEST_PATHS if p in files), None)
    if path is None:
        return None
    try:
        raw = _read(archive, files[path], MAX_MANIFEST_BYTES)
    except PluginError as exc:
        raise PluginError(f"{path} {exc}") from exc
    if len(raw) > MAX_MANIFEST_BYTES:
        raise PluginError(f"{path} is larger than {MAX_MANIFEST_BYTES // 1024} KB")
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError) as exc:
        raise PluginError(f"{path} is not valid JSON") from exc
    if not isinstance(data, dict):
        raise PluginError(f"{path} must hold a JSON object")
    return data


def _homepage(value: object) -> str:
    text = clean_text(value, 300)
    return text if re.match(r"^https?://[^\s]+$", text) else ""


def _folder(path: str) -> str:
    return path.rpartition("/")[0]


def _is_skill(path: str) -> bool:
    return path.rpartition("/")[2].lower() == "skill.md"


def _extra_files(files: dict[str, zipfile.ZipInfo], skill_paths: list[str]) -> dict[str, int]:
    counts = {_folder(path): 0 for path in skill_paths}
    for path in files:
        if _is_skill(path) or path in MANIFEST_PATHS:
            continue
        folder = _folder(path)
        while folder not in counts and folder:
            folder = _folder(folder)
        if folder in counts:
            counts[folder] += 1
    return counts


def _read_skill(archive: zipfile.ZipFile, info: zipfile.ZipInfo, path: str, fallback: str) -> PluginSkill:
    skill = PluginSkill(name=fallback, path=path, size=info.file_size)
    try:
        raw = _read(archive, info, MAX_SKILL_BYTES)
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
        parsed = parse_skill_text(text)
        skill.name = clean_text(parsed.name, 200) or fallback
        skill.description = clean_text(parsed.description, 2000)
        if not too_large:
            validate_custom_skill(parsed.name, text)
    except SkillError as exc:
        skill.reason = str(exc)
    if too_large:
        skill.reason = f"playbook is larger than {MAX_SKILL_BYTES // 1024} KB"
        return skill
    skill.text = text
    skill.size = len(raw)
    if skill.reason is None and _HIDDEN_TEXT.search(text):
        skill.reason = "the text holds hidden control characters"
    return skill


def read_plugin(data: bytes, default_name: str) -> PluginBundle:
    """Read the manifest and every skill of a plugin, without writing anything to disk."""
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
        manifest = _manifest(archive, files)
        paths = sorted(path for path in files if _is_skill(path))
        if manifest is not None:
            paths = [path for path in paths if path.startswith("skills/")] or paths
        if not paths:
            raise PluginError("no SKILL.md file was found")
        if len(paths) > MAX_SKILLS:
            raise PluginError(f"the plugin holds more than {MAX_SKILLS} skills")

        fields = manifest or {}
        author = fields.get("author")
        bundle = PluginBundle(
            name=clean_text(fields.get("name"), 100) or clean_text(default_name, 100) or "plugin",
            version=clean_text(fields.get("version"), 50),
            description=clean_text(fields.get("description"), 500),
            author=clean_text(author.get("name") if isinstance(author, dict) else author, 100),
            license=clean_text(fields.get("license"), 100),
            homepage=_homepage(fields.get("homepage")),
        )
        extras = _extra_files(files, paths)
        seen: set[str] = set()
        total = 0
        for path in paths:
            folder = _folder(path)
            fallback = clean_text(folder.rpartition("/")[2], 80) or bundle.name
            skill = _read_skill(archive, files[path], path, fallback)
            total += len(skill.text)
            if total > MAX_SKILL_TEXT_BYTES:
                raise PluginError("the skills hold more text than can be imported at once")
            skill.extra_files = extras.get(folder, 0)
            if skill.reason is None:
                if skill.slug in seen:
                    skill.reason = "another skill in this plugin has the same name"
                seen.add(skill.slug)
            bundle.skills.append(skill)
    return bundle
