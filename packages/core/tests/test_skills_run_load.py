"""A run reads the stored playbook overlay when it starts."""

import pytest
from redcell_core.db import session_scope
from redcell_core.engine.runner import LiveRunner
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo
from redcell_core.repositories import skills as skills_repo
from redcell_core.skills import clear_cache

XSS = "Cross-site scripting testing"
CUSTOM = (
    "---\nname: Widget audit\ndescription: Audit widgets.\nkinds: general\n"
    "keywords: widget, gadget\n---\nCheck every widget.\n"
)


@pytest.mark.asyncio
async def test_load_applies_disabled_and_custom_playbooks():
    clear_cache()
    async with session_scope() as s:
        await skills_repo.delete_row(s, XSS)
        await skills_repo.delete_row(s, "Widget audit")
        ses = await sessions_repo.create(s, {"name": "SkillsLoad", "client": "C", "kind": "general",
                                             "scope": ["*.t"], "targets": ["https://t"]})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running",
                                         "phase": "Reconnaissance", "model": "kimi-k3",
                                         "started_at": "2026-12-01T00:00:00Z"})
        await skills_repo.set_enabled(s, XSS, False)
        await skills_repo.save_body(s, "Widget audit", CUSTOM)
    try:
        r = LiveRunner(object(), run.id)
        r.llm = object()
        r.backend = object()
        await r._load()
        names = {k.name for k in r._playbooks}
        assert XSS not in names
        assert "Widget audit" in names
        chosen, unknown = r._select_playbooks("look around", [XSS, "Widget audit"])
        assert [k.name for k in chosen][:1] == ["Widget audit"]
        assert unknown == [XSS]
        listed = {row["name"] for row in r._list_skills()["skills"]}
        assert XSS not in listed
        assert "Widget audit" in listed
    finally:
        async with session_scope() as s:
            await skills_repo.delete_row(s, XSS)
            await skills_repo.delete_row(s, "Widget audit")
