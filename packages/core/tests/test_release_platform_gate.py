"""Tests for scripts/release_platform_gate.py and release.yml gate wiring."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

_ROOT = Path(__file__).resolve().parents[3]
_SCRIPT = _ROOT / "scripts" / "release_platform_gate.py"
_WORKFLOW = _ROOT / ".github" / "workflows" / "release.yml"

_spec = importlib.util.spec_from_file_location("release_platform_gate", _SCRIPT)
assert _spec and _spec.loader
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)


def _index(*entries: dict) -> str:
    return json.dumps({"schemaVersion": 2, "manifests": list(entries)})


def _entry(os_name: str, arch: str, annotations: dict | None = None) -> dict:
    item: dict = {"platform": {"os": os_name, "architecture": arch}}
    if annotations is not None:
        item["annotations"] = annotations
    return item


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "{not json",
        "null",
        "[]",
        '"linux/amd64"',
        json.dumps({"schemaVersion": 2, "config": {}, "layers": []}),
        json.dumps({"schemaVersion": 2, "manifests": {}}),
        json.dumps({"schemaVersion": 2, "manifests": "linux/amd64"}),
    ],
)
def test_invalid_or_single_image_manifest_returns_false(raw: str):
    assert gate.has_required_platforms(raw) is False


def test_amd64_only_index_returns_false():
    raw = _index(_entry("linux", "amd64"))
    assert gate.has_required_platforms(raw) is False


@pytest.mark.parametrize(
    "extra",
    [
        _entry("unknown", "unknown"),
        _entry("unknown", "arm64"),
        _entry("linux", "unknown"),
        _entry("linux", "arm64", {"vnd.docker.reference.type": "attestation-manifest"}),
    ],
)
def test_amd64_with_attestation_entries_returns_false(extra: dict):
    raw = _index(_entry("linux", "amd64"), extra)
    assert gate.has_required_platforms(raw) is False


def test_malformed_manifest_entries_are_ignored():
    raw = json.dumps(
        {
            "schemaVersion": 2,
            "manifests": [
                None,
                "invalid",
                {"platform": None},
                {"platform": {"os": ["linux"], "architecture": "arm64"}},
                {"platform": {"os": "linux", "architecture": "amd64"}, "annotations": None},
                {"platform": {"os": "linux", "architecture": "arm64"}, "annotations": "none"},
            ],
        }
    )
    assert gate.has_required_platforms(raw) is True


def test_both_platforms_present_returns_true():
    assert gate.has_required_platforms(_index(_entry("linux", "amd64"), _entry("linux", "arm64"))) is True


def test_both_platforms_with_attestation_entries_returns_true():
    raw = _index(
        _entry("linux", "amd64"),
        _entry("linux", "arm64"),
        _entry("unknown", "unknown", {"vnd.docker.reference.type": "attestation-manifest"}),
        _entry("linux", "arm64", {"vnd.docker.reference.type": "attestation-manifest"}),
    )
    assert gate.has_required_platforms(raw) is True


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", "publish=true\n"),
        (_index(_entry("linux", "amd64")), "publish=true\n"),
        (
            _index(
                _entry("linux", "amd64"),
                _entry("linux", "arm64", {"vnd.docker.reference.type": "attestation-manifest"}),
            ),
            "publish=true\n",
        ),
        (_index(_entry("linux", "amd64"), _entry("linux", "arm64")), "publish=false\n"),
    ],
)
def test_cli_outputs_publish_flag(raw: str, expected: str):
    proc = subprocess.run(
        [sys.executable, str(_SCRIPT)],
        input=raw,
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0
    assert proc.stdout == expected


def test_release_workflow_uses_gate_script_and_retains_digests():
    workflow = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    jobs = workflow["jobs"]

    gate_jobs = []
    upload_jobs = []
    for name, job in jobs.items():
        steps = job.get("steps", [])
        checkout_idx = next(
            (i for i, step in enumerate(steps) if str(step.get("uses", "")).startswith("actions/checkout@")),
            None,
        )
        for i, step in enumerate(steps):
            if step.get("id") == "gate":
                gate_jobs.append(name)
                assert checkout_idx is not None and checkout_idx < i, f"{name} runs gate before checkout"
                assert "scripts/release_platform_gate.py" in step.get("run", "")
                assert "publish=false" in step.get("run", "")
            if step.get("name") == "Upload digest":
                upload_jobs.append(name)
                assert step["with"]["retention-days"] >= 14, f"{name} digest retention is too short"

    assert set(gate_jobs) == {"images", "merge-images", "mobile", "merge-mobile"}
    assert set(upload_jobs) == {"images", "mobile"}


@pytest.mark.parametrize(("platform", "expected"), [("linux/amd64", "publish=false\n"), ("linux/arm64", "publish=true\n")])
def test_cli_checks_only_the_platform_it_is_given(platform: str, expected: str):
    proc = subprocess.run(
        [sys.executable, str(_SCRIPT), platform],
        input=_index(_entry("linux", "amd64")),
        text=True,
        capture_output=True,
        check=True,
    )
    assert proc.stdout == expected


def test_only_arm64_builds_may_fail_without_stopping_the_release():
    jobs = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    for name in ("images", "mobile"):
        assert jobs[name]["continue-on-error"] == "${{ matrix.arch == 'arm64' }}"
        gate_step = next(step for step in jobs[name]["steps"] if step.get("id") == "gate")
        assert "release_platform_gate.py ${{ matrix.platform }}" in gate_step["run"]


@pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"), reason="needs a POSIX bash")
@pytest.mark.parametrize(
    ("digests", "sources"),
    [
        ({"amd64": "sha256:a", "arm64": "sha256:b"}, ["img@sha256:a", "img@sha256:b"]),
        ({"amd64": "sha256:a"}, ["img@sha256:a"]),
        ({"arm64": "sha256:b"}, ["img:1.0.0", "img@sha256:b"]),
        ({}, None),
    ],
)
def test_manifest_keeps_amd64_when_arm64_is_missing(tmp_path: Path, digests: dict, sources: list[str] | None):
    jobs = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    step = next(s for s in jobs["merge-images"]["steps"] if s.get("name") == "Create multi-arch manifest")
    folder = tmp_path / "digests"
    folder.mkdir()
    for arch, digest in digests.items():
        (folder / f"{arch}.digest").write_text(f"{digest}\n", encoding="utf-8")
    script = (
        step["run"]
        .replace("${{ steps.v.outputs.image }}", "img")
        .replace("${{ steps.v.outputs.version }}", "1.0.0")
        .replace("/tmp/digests", folder.as_posix())
    )
    calls = tmp_path / "calls"
    stub = f'docker() {{ printf "%s\\n" "$@" > "{calls.as_posix()}"; }}\n'
    subprocess.run(["bash", "-e", "-c", stub + script], check=True, capture_output=True)

    if sources is None:
        assert not calls.exists()
    else:
        expected = ["buildx", "imagetools", "create", "-t", "img:1.0.0", "-t", "img:latest", *sources]
        assert calls.read_text(encoding="utf-8").splitlines() == expected
