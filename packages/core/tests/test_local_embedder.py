import asyncio
import hashlib
import io
import sys
import threading

import pytest
from redcell_core import embed_model, local_embedder
from redcell_core.config import settings
from redcell_core.local_embedder import RETRY_SECONDS, LocalEmbedder, Unavailable


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


def _loader(loads, encode=None):
    def load():
        loads.append(threading.current_thread().name)
        return encode or (lambda texts: [[float(len(t))] for t in texts])
    return load


@pytest.fixture
def warnings(monkeypatch):
    seen = []
    monkeypatch.setattr(local_embedder._log, "warning", lambda msg, *a, **k: seen.append(msg % a))
    return seen


async def test_loads_on_first_use_once_and_outside_the_event_loop():
    loads = []
    embedder = LocalEmbedder(_loader(loads), idle_seconds=0)
    assert not embedder.loaded and loads == []
    results = await asyncio.gather(*(embedder.embed(["a" * n]) for n in (1, 2, 3)))
    assert results == [[[1.0]], [[2.0]], [[3.0]]]
    assert len(loads) == 1 and loads[0].startswith("embed")


async def test_unloads_when_idle_and_loads_again():
    loads = []
    embedder = LocalEmbedder(_loader(loads), idle_seconds=0.05)
    await embedder.embed(["a"])
    for _ in range(100):
        if not embedder.loaded:
            break
        await asyncio.sleep(0.02)
    assert not embedder.loaded
    assert await embedder.embed(["ab"]) == [[2.0]] and len(loads) == 2


async def test_use_during_the_idle_period_keeps_the_model():
    clock = Clock()
    embedder = LocalEmbedder(_loader([]), idle_seconds=60, clock=clock)
    await embedder.embed(["a"])
    clock.now += 59
    embedder._release()
    assert embedder.loaded
    clock.now += 2
    embedder._timer.cancel()
    embedder._release()
    assert not embedder.loaded


async def test_a_model_that_cannot_load_warns_once_and_is_tried_again_later(warnings):
    clock, attempts = Clock(), []

    def load():
        attempts.append(1)
        if len(attempts) < 3:
            raise MemoryError("no room")
        return lambda texts: [[1.0] for _ in texts]

    embedder = LocalEmbedder(load, idle_seconds=0, clock=clock)
    for _ in range(3):
        with pytest.raises(Unavailable):
            await embedder.embed(["a"])
    assert len(attempts) == 1 and embedder.problem == "MemoryError: no room"
    clock.now += RETRY_SECONDS + 1
    with pytest.raises(Unavailable):
        await embedder.embed(["a"])
    assert len(attempts) == 2 and len(warnings) == 1
    clock.now += RETRY_SECONDS + 1
    assert await embedder.embed(["a"]) == [[1.0]]
    assert embedder.problem is None


def test_missing_files_are_not_fetched_when_offline(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "embed_cache", str(tmp_path))
    monkeypatch.setattr(embed_model, "download", lambda root: pytest.fail("tried to download"))
    with pytest.raises(Unavailable, match="the model files are not in"):
        local_embedder.load_model()


def test_a_server_with_too_little_free_memory_does_not_load(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "embed_cache", str(tmp_path))
    monkeypatch.setattr(embed_model, "present", lambda root: True)
    monkeypatch.setattr(local_embedder, "free_memory_mb", lambda: 90)
    monkeypatch.setitem(sys.modules, "fastembed", None)
    with pytest.raises(Unavailable, match="only 90 MB of memory is free and it needs 200 MB"):
        local_embedder.load_model()


def test_a_missing_library_is_an_ordinary_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "embed_cache", str(tmp_path))
    monkeypatch.setattr(embed_model, "present", lambda root: True)
    monkeypatch.setattr(local_embedder, "free_memory_mb", lambda: None)
    monkeypatch.setitem(sys.modules, "fastembed", None)
    with pytest.raises(ImportError):
        local_embedder.load_model()


def test_the_smaller_of_host_and_container_memory_counts(monkeypatch):
    mb = 1024 * 1024
    monkeypatch.setattr(local_embedder, "_meminfo_available", lambda: 900 * mb)
    monkeypatch.setattr(local_embedder, "_container_available", lambda: 300 * mb)
    assert local_embedder.free_memory_mb() == 300
    monkeypatch.setattr(local_embedder, "_container_available", lambda: None)
    assert local_embedder.free_memory_mb() == 900


def test_a_download_with_the_wrong_content_is_thrown_away(monkeypatch, tmp_path):
    source = tmp_path / "source"
    source.write_bytes(b"not the model")
    target = tmp_path / "model.onnx"
    with pytest.raises(ValueError, match="checksum"):
        embed_model._fetch(source.as_uri(), target, "0" * 64)
    assert not target.exists() and list(tmp_path.iterdir()) == [source]


def test_two_downloads_of_the_same_file_do_not_disturb_each_other(monkeypatch, tmp_path):
    content, target = b"the model", tmp_path / "model.onnx"
    sha256 = hashlib.sha256(content).hexdigest()
    started = []

    class Response(io.BytesIO):
        def read(self, size=-1):
            if len(started) == 1:
                embed_model._fetch("https://files.test/model", target, sha256)
            return super().read(size)

    def urlopen(url, timeout):
        started.append(url)
        return Response(content)

    monkeypatch.setattr(embed_model.urllib.request, "urlopen", urlopen)
    embed_model._fetch("https://files.test/model", target, sha256)
    assert len(started) == 2
    assert target.read_bytes() == content and list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize("finished", [True, False])
def test_a_download_that_lost_the_race_uses_the_file_that_is_there(monkeypatch, tmp_path, finished):
    source, target = tmp_path / "source", tmp_path / "model.onnx"
    source.write_bytes(b"the model")
    target.write_bytes(b"the model" if finished else b"half")

    def busy(self, other):
        raise PermissionError("the file is in use")

    monkeypatch.setattr(type(target), "replace", busy)
    sha256 = hashlib.sha256(b"the model").hexdigest()
    if finished:
        embed_model._fetch(source.as_uri(), target, sha256)
    else:
        with pytest.raises(PermissionError):
            embed_model._fetch(source.as_uri(), target, sha256)
    assert sorted(tmp_path.iterdir()) == [target, source]
