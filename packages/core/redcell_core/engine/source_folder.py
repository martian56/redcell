"""Which local folders a code session may mount at /src. The container that gets the mount runs
untrusted tools, so folders that expose the host's system or its Docker socket are refused."""

from __future__ import annotations

import ntpath
import os
import posixpath
import re
from os.path import realpath

from .run.support import is_source_url, normalize_source

_SYSTEM = ("/boot", "/dev", "/etc", "/proc", "/run", "/sys", "/var/run", "/var/lib/docker", "/var/lib/containerd",
           "/var/lib/containers", "/var/snap/docker")
_HOMES = ("/root", "/home", "/Users")
_WINDOWS_SYSTEM = ("/windows", "/programdata")
_DRIVE = re.compile(r"^[A-Za-z]:[\\/]")
_SOCKET = "docker.sock"


class SourceFolderError(ValueError):
    pass


def _inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def _is_home(path: str) -> bool:
    if path in _HOMES:
        return True
    parent, _, name = path.rpartition("/")
    return parent in _HOMES[1:] and bool(name)


def _hidden_in_home(path: str) -> bool:
    parts = path.split("/")[1:]
    below = parts[1:] if parts[0] == "root" else parts[2:] if f"/{parts[0]}" in _HOMES else []
    return bool(below) and below[0].startswith(".")


def _exposes_host(path: str) -> bool:
    drive = _DRIVE.match(path + "/") is not None
    path = path.replace("\\", "/")
    if drive:
        path = path[2:]
    path = "/" + posixpath.normpath(path).strip("/")
    if drive:
        path = path.lower()
        if any(_inside(path, folder) for folder in _WINDOWS_SYSTEM):
            return True
        if _inside(path, "/users"):
            path = "/Users" + path[len("/users"):]
    if path == "/" or _SOCKET in path.split("/"):
        return True
    if not drive and any(_inside(path, folder) or _inside(folder, path) for folder in _SYSTEM):
        return True
    return _is_home(path) or _hidden_in_home(path)


def mountable_folder(source: str) -> str:
    """The folder to mount for a source, or SourceFolderError with the reason it is refused."""
    folder = source.strip()
    drive = _DRIVE.match(folder) is not None
    if not drive and (not folder.startswith("/") or folder.startswith("//")):
        raise SourceFolderError("The source must be a git URL or the full path of a folder, "
                                "for example /srv/code/app.")
    if ":" in (folder[2:] if drive else folder) or any(ord(c) < 32 for c in folder):
        raise SourceFolderError("The source folder cannot contain a colon or control characters.")
    if ".." in re.split(r"[\\/]", folder):
        folder = ntpath.normpath(folder) if drive else posixpath.normpath(folder)
    try:
        resolved = folder if drive and os.name != "nt" else realpath(source.strip())
        has_socket = os.path.lexists(os.path.join(resolved, _SOCKET))
    except (OSError, ValueError):
        raise SourceFolderError(f"The source folder {folder} cannot be resolved.") from None
    if has_socket or _exposes_host(folder) or _exposes_host(resolved):
        raise SourceFolderError(
            f"The source folder {folder} is refused because it would expose this host's system files, home "
            "folders or Docker socket. Use the folder that holds only the code to review.")
    return folder


def source_problem(kind: str | None, source: str | None) -> str | None:
    """Why a session of this kind cannot use this source, or None. Only code sessions mount a folder."""
    text = normalize_source(source)
    if kind != "code" or not text or is_source_url(text):
        return None
    try:
        mountable_folder(text)
    except SourceFolderError as exc:
        return str(exc)
    return None
