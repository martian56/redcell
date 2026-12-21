"""Run-start staging must not let an older upload shadow a newer one (issue #584)."""

from types import SimpleNamespace

from redcell_core.engine.runner import _newest_per_filename


def _row(rid: str, filename: str, created_at: str, kind: str) -> SimpleNamespace:
    return SimpleNamespace(id=rid, filename=filename, created_at=created_at, kind=kind)


def test_newest_upload_wins_on_name_collision():
    # Assessment rows are listed before chat rows, so the newest app.apk is a chat
    # upload and the older one is an assessment upload. The newer one must survive.
    old_assessment = _row("a1", "app.apk", "2026-01-01T10:00:00+00:00", "assessment")
    new_chat = _row("c2", "app.apk", "2026-01-02T10:00:00+00:00", "chat")
    other = _row("a3", "notes.txt", "2026-01-01T09:00:00+00:00", "assessment")

    kept = _newest_per_filename([old_assessment, other, new_chat])

    assert [r.id for r in kept] == ["a3", "c2"]
    assert sum(1 for r in kept if r.filename == "app.apk") == 1
