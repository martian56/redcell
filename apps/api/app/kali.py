"""Which Kali execution image this install uses, and which one its release expects."""

from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path
from urllib.parse import quote

from .releases import norm

_SEMVER = re.compile(r"^v?\d+\.\d+(\.\d+)?$")
_DOCKER_SOCK = "/var/run/docker.sock"
VERSION_LABEL = "io.redcell.kali.version"


def split_image(image: str) -> tuple[str, str | None, str | None]:
    ref, _, digest = image.partition("@")
    slash = ref.rfind("/")
    colon = ref.rfind(":")
    if colon > slash:
        return ref[:colon], ref[colon + 1:], digest or None
    return ref, None, digest or None


def expected_version() -> str | None:
    env = (os.environ.get("REDCELL_KALI_VERSION") or "").strip()
    if env:
        return env
    for parent in Path(__file__).resolve().parents:
        path = parent / "docker" / "kali" / "VERSION"
        if path.is_file():
            try:
                return path.read_text().strip() or None
            except OSError:
                return None
    return None


async def _inspect_socket(image: str) -> dict | None:
    if not os.path.exists(_DOCKER_SOCK):
        return None
    try:
        import httpx

        transport = httpx.AsyncHTTPTransport(uds=_DOCKER_SOCK)
        async with httpx.AsyncClient(transport=transport, base_url="http://docker", timeout=5.0) as client:
            r = await client.get(f"/images/{quote(image, safe='')}/json")
            if r.status_code == 404:
                return {}
            r.raise_for_status()
            data = r.json()
            return data if isinstance(data, dict) else None
    except Exception:
        return None


async def _inspect_cli(image: str) -> dict | None:
    try:
        proc = await asyncio.create_subprocess_exec(
            "docker", "image", "inspect", "--format", "{{json .}}", image,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    except Exception:
        return None
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=10)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        return None
    except Exception:
        return None
    if proc.returncode != 0:
        text = (err or b"").decode(errors="replace").lower()
        return {} if "no such image" in text else None
    try:
        data = json.loads(out.decode(errors="replace").strip() or "null")
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


async def inspect_image(image: str) -> dict | None:
    """The image's inspect data, {} when it is not on this host, None when Docker can't be asked."""
    found = await _inspect_socket(image)
    if found is not None:
        return found
    return await _inspect_cli(image)


def version_from_inspect(repo: str, data: dict) -> str | None:
    labels = (data.get("Config") or {}).get("Labels") or {}
    label = str(labels.get(VERSION_LABEL) or "").strip()
    if label and _SEMVER.match(label):
        return label.lstrip("vV")
    tags = [t for t in (data.get("RepoTags") or []) if isinstance(t, str)]
    versions = []
    for t in tags:
        r, tag, _ = split_image(t)
        if r == repo and tag and _SEMVER.match(tag):
            versions.append(tag.lstrip("vV"))
    if versions:
        return max(versions, key=norm)
    return None


async def kali_status(image: str, release_expects: str | None) -> dict:
    repo, tag, digest = split_image(image)
    expected = expected_version()
    in_use: str | None = None
    detail = ""
    if tag and _SEMVER.match(tag):
        in_use = tag.lstrip("vV")
    else:
        data = await inspect_image(image)
        if data is None:
            detail = "Docker could not be asked about the image on this host."
        elif not data:
            detail = "The image is not on this host yet. It is pulled the first time a session needs it."
        else:
            in_use = version_from_inspect(repo, data)
            if in_use is None:
                detail = "The image on this host does not record its version, so it can't be compared."
    differs = None
    if in_use and expected:
        differs = norm(in_use) != norm(expected)
    pinned = bool(digest) or bool(tag and tag != "latest")
    if differs and pinned:
        detail = (f"Settings pin the Kali image to {tag or digest}. Change it under Settings, Execution "
                  f"to {repo}:{expected} to use the version this release expects.")
    return {
        "image": image,
        "in_use": in_use,
        "expected": expected,
        "latest_release_expects": release_expects,
        "differs": differs,
        "pull_command": None if pinned else f"docker pull {image}",
        "detail": detail,
    }
