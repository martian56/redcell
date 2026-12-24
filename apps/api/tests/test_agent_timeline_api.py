import asyncio

from app.main import app
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.repositories import agents as agents_repo


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


async def _add_agents(rid: str) -> tuple[str, str]:
    base = {"run_id": rid, "role": "executor", "status": "done", "action": "", "calls": 2}
    async with session_scope() as s:
        old = await agents_repo.add(s, {**base, "name": "old", "started_at": None})
        new = await agents_repo.add(s, {**base, "name": "new", "objective": "Map the hosts", "objective_id": "t1",
                                        "outcome": "3 hosts", "findings_count": 2,
                                        "finished_at": "2099-01-01T00:00:00+00:00"})
        return old.id, new.id


def test_agent_timeline_fields_are_in_the_graph_and_the_single_agent():
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login",
                      json={"username": "admin", "password": "admin"}).status_code == 200
        sid = c.post("/api/v1/sessions", json={"name": "Timeline", "client": "QA", "scope": ["*.t"],
                                               "targets": ["https://t"]}).json()["id"]
        rid = c.post(f"/api/v1/sessions/{sid}/runs", json={"name": "r", "model": "kimi-k3"}).json()["id"]
        old_id, new_id = c.portal.call(_add_agents, rid)

        nodes = {n["id"]: n for n in c.get(f"/api/v1/runs/{rid}/agents").json()["nodes"]}
        new = nodes[new_id]
        assert (new["objective"], new["objectiveId"]) == ("Map the hosts", "t1")
        assert (new["outcome"], new["findingsCount"]) == ("3 hosts", 2)
        assert new["startedAt"] and new["finishedAt"] == "2099-01-01T00:00:00+00:00"
        assert c.get(f"/api/v1/agents/{new_id}").json() == new

        old = nodes[old_id]
        assert all(old[k] is None for k in ("objective", "objectiveId", "startedAt", "finishedAt",
                                            "outcome", "findingsCount"))
        root = next(n for n in nodes.values() if n["role"] == "root")
        assert root["startedAt"] and root["finishedAt"] is None
