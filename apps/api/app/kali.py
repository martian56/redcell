"""Which Kali and mobile execution images this install uses, and which ones its release expects."""

from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from .releases import norm

_SEMVER = re.compile(r"^v?\d+\.\d+(\.\d+)?$")
_DOCKER_SOCK = "/var/run/docker.sock"


@dataclass(frozen=True)
class ExecutionImage:
    name: str
    directory: str
    env: str
    label: str


KALI = ExecutionImage("Kali", "kali", "REDCELL_KALI_VERSION", "io.redcell.kali.version")
MOBILE = ExecutionImage("mobile", "mobile", "REDCELL_MOBILE_VERSION", "io.redcell.mobile.version")


def split_image(image: str) -> tuple[str, str | None, str | None]:
    ref, _, digest = image.partition("@")
    slash = ref.rfind("/")
    colon = ref.rfind(":")
    if colon > slash:
        return ref[:colon], ref[colon + 1:], digest or None
    return ref, None, digest or None


def expected_version(kind: ExecutionImage) -> str | None:
    env = (os.environ.get(kind.env) or "").strip()
    if env:
        return env
    for parent in Path(__file__).resolve().parents:
        path = parent / "docker" / kind.directory / "VERSION"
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


def version_from_inspect(kind: ExecutionImage, repo: str, data: dict) -> str | None:
    labels = (data.get("Config") or {}).get("Labels") or {}
    label = str(labels.get(kind.label) or "").strip()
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


async def image_status(kind: ExecutionImage, image: str, release_expects: str | None) -> dict:
    repo, tag, digest = split_image(image)
    expected = expected_version(kind)
    pinned = bool(digest) or bool(tag and tag != "latest")
    in_use: str | None = None
    detail = ""
    if tag and not digest and _SEMVER.match(tag):
        in_use = tag.lstrip("vV")
    else:
        data = await inspect_image(image)
        if data is None:
            detail = "Docker could not be asked about the image on this host."
        elif not data:
            detail = "The image is not on this host yet. It is pulled the first time a session needs it."
        else:
            in_use = version_from_inspect(kind, repo, data)
            if in_use is None:
                detail = "The image on this host does not record its version, so it can't be compared."
                if not pinned:
                    detail += f" Run docker pull {image} on the server to get the current one."
    differs = None
    if in_use and expected:
        differs = norm(in_use) != norm(expected)
    if differs and pinned:
        detail = (f"Settings pin the {kind.name} image to {digest or tag}. Change it under Settings, Execution "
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
