"""Embeddings from the model that runs inside REDCELL, on the CPU and without an API key.

One model per process, loaded on first use, run in its own thread and dropped after an idle period.
Texts go through one by one: the model scales its numbers over the whole batch, so a batch would give
a text a slightly different vector each time, and on one core it is not faster either.
Anything that keeps it from loading turns into Unavailable, so callers can match by keywords instead.
"""

from __future__ import annotations

import asyncio
import contextlib
import gc
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import embed_model
from .config import settings
from .logs import get_logger

RETRY_SECONDS = 600.0

Encode = Callable[[Sequence[str]], list[list[float]]]

_log = get_logger("local_embedder")


class Unavailable(RuntimeError):
    pass


def cache_dir() -> Path:
    return Path(settings.embed_cache) if settings.embed_cache else Path.home() / ".cache" / "redcell" / "embed"


def _read_int(path: str) -> int | None:
    try:
        return int(Path(path).read_text().strip())
    except (OSError, ValueError):
        return None


def _meminfo_available() -> int | None:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def _container_available() -> int | None:
    limit, used = _read_int("/sys/fs/cgroup/memory.max"), _read_int("/sys/fs/cgroup/memory.current")
    if limit is None or used is None:
        return None
    cached = 0
    with contextlib.suppress(OSError, ValueError, IndexError):
        for line in Path("/sys/fs/cgroup/memory.stat").read_text().splitlines():
            if line.startswith("inactive_file "):
                cached = int(line.split()[1])
    return limit - used + cached


def free_memory_mb() -> int | None:
    """Memory this process can still use, from the host and the container limit. None where neither is known."""
    known = [n for n in (_meminfo_available(), _container_available()) if n is not None]
    return min(known) // (1024 * 1024) if known else None


def load_model() -> Encode:
    root = cache_dir()
    if not embed_model.present(root):
        if settings.embed_offline:
            raise Unavailable(f"the model files are not in {root}")
        _log.info("downloading the embedding model, about %s MB, to %s", embed_model.DOWNLOAD_MB, root)
        embed_model.download(root)
    free = free_memory_mb()
    if free is not None and free < settings.embed_min_free_mb:
        raise Unavailable(f"only {free} MB of memory is free and it needs {settings.embed_min_free_mb} MB")
    from fastembed import TextEmbedding

    model = TextEmbedding(embed_model.NAME, specific_model_path=str(embed_model.directory(root)),
                          cache_dir=str(root), threads=settings.embed_threads, providers=["CPUExecutionProvider"])
    model.model.tokenizer.enable_truncation(max_length=embed_model.MAX_TOKENS)

    def encode(texts: Sequence[str]) -> list[list[float]]:
        return [v.tolist() for v in model.embed(list(texts), batch_size=1)]

    return encode


def _return_freed_memory() -> None:
    gc.collect()
    with contextlib.suppress(Exception):
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)


class LocalEmbedder:
    def __init__(self, load: Callable[[], Encode] = load_model, idle_seconds: float | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._load = load
        self._idle = settings.embed_idle_seconds if idle_seconds is None else idle_seconds
        self._clock = clock
        self._thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="embed")
        self._encode: Encode | None = None
        self._timer: threading.Timer | None = None
        self._last_used = 0.0
        self._retry_at = 0.0
        self._warned = False
        self.problem: str | None = None

    @property
    def loaded(self) -> bool:
        return self._encode is not None

    @property
    def blocked_by(self) -> str | None:
        """Why the model is not tried now. None again once the next attempt is due."""
        return self.problem if self._clock() < self._retry_at else None

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return await asyncio.get_running_loop().run_in_executor(self._thread, self._run, list(texts))

    def _run(self, texts: list[str]) -> list[list[float]]:
        if self.blocked_by:
            raise Unavailable(self.problem)
        try:
            if self._encode is None:
                self._encode = self._load()
            vectors = self._encode(texts)
        except Exception as exc:
            self._fail(exc)
            raise Unavailable(self.problem) from exc
        self.problem, self._warned = None, False
        self._last_used = self._clock()
        self._arm(self._idle)
        return vectors

    def _fail(self, exc: Exception) -> None:
        self._encode = None
        self.problem = str(exc) if isinstance(exc, Unavailable) else f"{type(exc).__name__}: {str(exc)[:200]}"
        self._retry_at = self._clock() + RETRY_SECONDS
        if not self._warned:
            self._warned = True
            _log.warning("the local embedding model cannot be used, so knowledge is matched by keywords: %s",
                         self.problem)

    def _arm(self, seconds: float) -> None:
        if self._timer is None and self._idle > 0:
            self._timer = threading.Timer(seconds, self._expire)
            self._timer.daemon = True
            self._timer.start()

    def _expire(self) -> None:
        with contextlib.suppress(RuntimeError):
            self._thread.submit(self._release)

    def _release(self) -> None:
        self._timer = None
        if self._encode is None:
            return
        left = self._last_used + self._idle - self._clock()
        if left > 0:
            self._arm(left)
            return
        self._encode = None
        _return_freed_memory()
        _log.info("unloaded the local embedding model after %.0f seconds without use", self._idle)


embedder = LocalEmbedder()
