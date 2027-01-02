import pytest
from redcell_core.config import Settings, settings
from redcell_core.storage import storage


@pytest.mark.asyncio
async def test_bucket_and_roundtrip():
    await storage.ensure_buckets()
    await storage.put(settings.bucket_uploads, "t/hello.txt", b"hi", "text/plain")
    assert await storage.get_bytes(settings.bucket_uploads, "t/hello.txt") == b"hi"
    chunks = [chunk async for chunk in storage.stream_get(settings.bucket_uploads, "t/hello.txt")]
    assert b"".join(chunks) == b"hi"
    await storage.delete(settings.bucket_uploads, "t/hello.txt")


def test_stale_presign_env_var_is_ignored(monkeypatch):
    monkeypatch.setenv("REDCELL_S3_PRESIGN_ENDPOINT", "http://localhost:8333")
    cfg = Settings()
    assert not hasattr(cfg, "s3_presign_endpoint")
    assert not hasattr(cfg, "presign_ttl_seconds")
