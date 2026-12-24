"""The embedding model REDCELL ships with: which files it is made of and how to fetch them.

Standard library only, so the Docker build can run this file on its own:
    python embed_model.py /opt/redcell/embed
"""

from __future__ import annotations

import hashlib
import sys
import urllib.request
import uuid
from pathlib import Path

NAME = "sentence-transformers/all-MiniLM-L6-v2"
DIMENSION = 384
MAX_TOKENS = 256
LICENSE = "Apache-2.0"
DOWNLOAD_MB = 24

_REPO = "Xenova/all-MiniLM-L6-v2"
_REVISION = "751bff37182d3f1213fa05d7196b954e230abad9"
_FILES = {
    "model.onnx": ("onnx/model_quantized.onnx", 22972370,
                   "afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1"),
    "tokenizer.json": ("tokenizer.json", 711661,
                       "da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0"),
    "tokenizer_config.json": ("tokenizer_config.json", 366,
                              "9261e7d79b44c8195c1cada2b453e55b00aeb81e907a6664974b4d7776172ab3"),
    "special_tokens_map.json": ("special_tokens_map.json", 125,
                                "b6d346be366a7d1d48332dbc9fdf3bf8960b5d879522b7799ddba59e76237ee3"),
    "config.json": ("config.json", 650, "7135149f7cffa1a573466c6e4d8423ed73b62fd2332c575bf738a0d033f70df7"),
}


def directory(root: str | Path) -> Path:
    return Path(root) / "all-MiniLM-L6-v2-int8"


def present(root: str | Path) -> bool:
    folder = directory(root)
    try:
        return all((folder / name).stat().st_size == size for name, (_, size, _) in _FILES.items())
    except OSError:
        return False


def _fetch(url: str, target: Path, sha256: str) -> None:
    partial = target.with_name(f"{target.name}.{uuid.uuid4().hex}.part")
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(url, timeout=60) as resp, partial.open("wb") as out:
            while chunk := resp.read(1 << 20):
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != sha256:
            raise ValueError(f"the checksum of {target.name} does not match")
        try:
            partial.replace(target)
        except OSError:
            if not (target.exists() and target.stat().st_size == partial.stat().st_size):
                raise
    finally:
        partial.unlink(missing_ok=True)


def download(root: str | Path) -> Path:
    """Fetch the files that are missing, check them against their known checksums and return the folder."""
    folder = directory(root)
    folder.mkdir(parents=True, exist_ok=True)
    for name, (remote, size, sha256) in _FILES.items():
        target = folder / name
        if not (target.exists() and target.stat().st_size == size):
            _fetch(f"https://huggingface.co/{_REPO}/resolve/{_REVISION}/{remote}", target, sha256)
    return folder


if __name__ == "__main__":
    print(download(sys.argv[1]))
