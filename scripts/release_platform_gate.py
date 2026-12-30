"""Gate release image builds on whether the platforms given as arguments (default: all) exist in GHCR."""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence

RELEASE_PLATFORMS = ("linux/amd64", "linux/arm64")


def has_required_platforms(inspect_json: str, required: Sequence[str] = RELEASE_PLATFORMS) -> bool:
    if not inspect_json:
        return False
    try:
        payload = json.loads(inspect_json)
    except (json.JSONDecodeError, TypeError):
        return False
    if not isinstance(payload, dict):
        return False
    manifests = payload.get("manifests")
    if not isinstance(manifests, list):
        return False

    found: set[str] = set()
    for entry in manifests:
        if not isinstance(entry, dict):
            continue
        annotations = entry.get("annotations")
        if isinstance(annotations, dict) and annotations.get("vnd.docker.reference.type") == "attestation-manifest":
            continue
        platform = entry.get("platform")
        if not isinstance(platform, dict):
            continue
        os_name = platform.get("os")
        arch = platform.get("architecture")
        if not isinstance(os_name, str) or not isinstance(arch, str):
            continue
        if os_name == "unknown" or arch == "unknown":
            continue
        found.add(f"{os_name}/{arch}")

    return all(platform in found for platform in required)


def main() -> int:
    raw = sys.stdin.read()
    required = sys.argv[1:] or RELEASE_PLATFORMS
    print("publish=false" if has_required_platforms(raw, required) else "publish=true")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
