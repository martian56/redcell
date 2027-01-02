"""End-to-end API smoke test against Postgres + Redis + SeaweedFS. Boots the app in
a TestClient (lifespan connects the bus), then hits the REST endpoints, file
upload/download, reports, and a WebSocket chat round-trip."""

import asyncio
import time

from fastapi.testclient import TestClient

# Ensure admin + providers exist, then release the bootstrap loop's connections.
from redcell_core import seed  # noqa: E402
from redcell_core.db import engine, session_scope  # noqa: E402
from redcell_core.repositories import runs as runs_repo  # noqa: E402
from redcell_core.repositories import session_servers as session_servers_repo  # noqa: E402
from starlette.websockets import WebSocketDisconnect


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


from app import background  # noqa: E402
from app.main import app  # noqa: E402


async def _set_running(rid):
    async with session_scope() as s:
        await runs_repo.set_status(s, rid, "running")


async def _drop_server_row(sid, server_id, role):
    async with session_scope() as s:
        await session_servers_repo.detach(s, sid, server_id, role)


async def _pending_count():
    return len(background.pending())


failures = []


def check(name, cond):
    print(("PASS" if cond else "FAIL"), name)
    if not cond:
        failures.append(name)


def test_api_smoke():
    # other tests may have unseeded the DB; boot here, and free the bootstrap
    # loop's connections before TestClient opens its own.
    asyncio.run(_boot())
    with TestClient(app) as c:
        r = c.get("/health")
        h = r.json()
        check("health", r.status_code == 200 and h["status"] in ("ok", "degraded"))
        check("health-no-version", "version" not in h and "mode" not in h and "bus" not in h)
        check("health-checks", set(h.get("checks", {})) == {"db", "redis", "storage"})
        check("docs-disabled", c.get("/openapi.json").status_code == 404 and c.get("/docs").status_code == 404)

        check("me-401-before-login", c.get("/api/v1/auth/me").status_code == 401)
        check("first-run", c.get("/api/v1/auth/first-run").status_code == 200)
        check("login-bad", c.post("/api/v1/auth/login", json={"username": "admin", "password": "nope"}).status_code == 401)
        r = c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"})
        check("login", r.status_code == 200 and r.json()["username"] == "admin")
        check("me-after-login", c.get("/api/v1/auth/me").status_code == 200)

        # session + run (independent of demo data)
        r = c.post("/api/v1/sessions", json={"name": "Smoke", "client": "QA", "scope": ["*.t"], "targets": ["https://t"]})
        check("create-session", r.status_code == 200 and "createdAt" in r.json() and "severityCounts" in r.json())
        sid = r.json()["id"]
        check("sessions-list", any(x["id"] == sid for x in c.get("/api/v1/sessions").json()))
        check("session-get", c.get(f"/api/v1/sessions/{sid}").status_code == 200)
        quiet = c.post("/api/v1/sessions", json={"name": "Quiet", "client": "QA", "noiseProfile": "quiet"}).json()["id"]
        check("session-noise-profile", c.get(f"/api/v1/sessions/{quiet}").json()["noiseProfile"] == "quiet")
        check("session-noise-profile-delete", c.delete(f"/api/v1/sessions/{quiet}").status_code == 204)
        loud = c.post("/api/v1/sessions", json={"name": "Loud", "client": "QA", "noiseProfile": "Quiet"})
        check("session-noise-profile-unknown", loud.status_code == 422)
        check("session-404", c.get("/api/v1/sessions/nope").status_code == 404)
        tmp = c.post("/api/v1/sessions", json={"name": "Tmp", "client": "QA", "scope": ["*.t"], "targets": ["https://t"]}).json()["id"]
        pr = c.patch(f"/api/v1/sessions/{tmp}", json={"status": "archived", "client": "QA2"})
        check("session-patch", pr.status_code == 200 and pr.json()["status"] == "archived" and pr.json()["client"] == "QA2")
        check("session-delete", c.delete(f"/api/v1/sessions/{tmp}").status_code == 204)
        check("session-delete-gone", c.get(f"/api/v1/sessions/{tmp}").status_code == 404)

        r = c.post(f"/api/v1/sessions/{sid}/runs", json={"name": "assess", "model": "kimi-k3"})
        check("create-run", r.status_code == 200 and r.json()["status"] == "queued")
        rid = r.json()["id"]
        check("runs-list", len(c.get(f"/api/v1/sessions/{sid}/runs").json()) >= 1)
        check("run-get", c.get(f"/api/v1/runs/{rid}").status_code == 200)

        g = c.get(f"/api/v1/runs/{rid}/agents").json()
        check("agent-graph-orchestrator", any(n["name"] == "orchestrator" for n in g["nodes"]))

        check("findings-empty", c.get(f"/api/v1/sessions/{sid}/findings").json() == [])

        r = c.post(f"/api/v1/sessions/{sid}/shells", json={"kind": "tool", "label": "nmap"})
        check("shell-open", r.status_code == 200)
        shid = r.json()["id"]
        check("shell-write", c.post(f"/api/v1/shells/{shid}/write", json={"data": "id\n"}).status_code == 200)
        check("shell-list", len(c.get(f"/api/v1/sessions/{sid}/shells").json()) >= 1)
        check("shell-close", c.delete(f"/api/v1/shells/{shid}").status_code == 204)

        r = c.post(f"/api/v1/sessions/{sid}/listeners", json={"kind": "tcp", "bind": "0.0.0.0:9001"})
        check("listener-not-faked", r.status_code == 405)
        check("listener-list", c.get(f"/api/v1/sessions/{sid}/listeners").json() == [])

        check("proxy-history", c.get(f"/api/v1/sessions/{sid}/proxy").status_code == 200)
        check("hosts", c.get(f"/api/v1/sessions/{sid}/hosts").status_code == 200)
        check("loot", c.get(f"/api/v1/sessions/{sid}/loot").status_code == 200)
        ig = c.get(f"/api/v1/sessions/{sid}/intel")
        check("intel", ig.status_code == 200 and ig.json() == {"entities": [], "relations": []})

        dr = c.get(f"/api/v1/runs/{rid}/decisions")
        check("run-decisions", dr.status_code == 200 and isinstance(dr.json(), list))
        check("run-decisions-404", c.get("/api/v1/runs/nope/decisions").status_code == 404)
        check("chat-history", c.get(f"/api/v1/runs/{rid}/chat").json() == [])
        r = c.post(f"/api/v1/runs/{rid}/chat", json={"text": "focus on auth"})
        check("chat-send", r.status_code == 200 and r.json()["role"] == "operator")
        c.portal.call(background.drain)

        st = c.get("/api/v1/settings").json()
        check("settings-get", "llm" in st and "execution" in st)
        check("settings-save", c.post("/api/v1/settings", json=st).status_code == 200)
        check("providers", len(c.get("/api/v1/providers").json()) >= 5)

        r = c.post("/api/v1/servers", json={"name": "t1", "host": "1.2.3.4", "username": "root", "authMethod": "password", "password": "x"})
        check("server-create", r.status_code == 200)
        srv_id = r.json()["id"]
        # multi-server: attach an execution + a pivot host, list, detach
        att = c.post(f"/api/v1/sessions/{sid}/servers", json={"serverId": srv_id, "role": "execution"})
        check("server-attach", att.status_code == 200 and {"serverId": srv_id, "role": "execution"} in att.json())
        check("session-server-mirror", c.get(f"/api/v1/sessions/{sid}").json()["serverId"] == srv_id)
        att2 = c.post(f"/api/v1/sessions/{sid}/servers", json={"serverId": srv_id, "role": "pivot"})
        check("server-attach-pivot", any(x["role"] == "pivot" for x in att2.json()))
        check("server-bad-role", c.post(f"/api/v1/sessions/{sid}/servers", json={"serverId": srv_id, "role": "bogus"}).status_code == 422)
        before = len(c.get("/api/v1/sessions").json())
        bad = c.post("/api/v1/sessions", json={"name": "bad role", "client": "x", "servers": [{"serverId": srv_id, "role": "bogus"}]})
        check("session-bad-role", bad.status_code == 422 and bad.json()["detail"] == "invalid server role: bogus")
        check("session-bad-role-not-created", len(c.get("/api/v1/sessions").json()) == before)
        other = c.delete(f"/api/v1/sessions/{sid}/servers/srv-other", params={"role": "execution"})
        check("server-detach-other", other.status_code == 200 and {"serverId": srv_id, "role": "execution"} in other.json())
        check("session-server-kept", c.get(f"/api/v1/sessions/{sid}").json()["serverId"] == srv_id)
        det = c.delete(f"/api/v1/sessions/{sid}/servers/{srv_id}", params={"role": "execution"})
        check("server-detach", det.status_code == 200 and all(x["role"] != "execution" for x in det.json()))
        check("session-server-unmirror", c.get(f"/api/v1/sessions/{sid}").json()["serverId"] is None)
        c.post(f"/api/v1/sessions/{sid}/servers", json={"serverId": srv_id, "role": "execution"})
        c.portal.call(_drop_server_row, sid, srv_id, "execution")
        check("session-server-without-row", c.get(f"/api/v1/sessions/{sid}").json()["serverId"] == srv_id)
        gone = c.delete(f"/api/v1/sessions/{sid}/servers/{srv_id}", params={"role": "execution"})
        check("server-detach-missing-row", gone.status_code == 200)
        check("session-server-cleared", c.get(f"/api/v1/sessions/{sid}").json()["serverId"] is None)
        check("server-delete-in-use", c.delete(f"/api/v1/servers/{srv_id}").status_code == 409)
        c.delete(f"/api/v1/sessions/{sid}/servers/{srv_id}", params={"role": "pivot"})
        check("server-delete", c.delete(f"/api/v1/servers/{srv_id}").status_code == 204)
        r = c.post("/api/v1/proxies", json={"label": "p1", "url": "http://p:8080", "kind": "http", "auth": "open"})
        check("proxy-create", r.status_code == 200)
        check("proxy-delete", c.delete(f"/api/v1/proxies/{r.json()['id']}").status_code == 204)

        fresh = {"name": "Smoke", "client": "QA", "scope": ["*.t"], "targets": ["https://t"]}
        count = len(c.get("/api/v1/sessions").json())
        bad_server = c.post("/api/v1/sessions", json={**fresh, "serverId": "srv-missing"})
        check("session-unknown-server", bad_server.status_code == 422 and "srv-missing" in bad_server.json()["detail"])
        bad_host = c.post("/api/v1/sessions", json={**fresh, "servers": [{"serverId": "srv-gone", "role": "pivot"}]})
        check("session-unknown-host", bad_host.status_code == 422 and "srv-gone" in bad_host.json()["detail"])
        empty_host = c.post("/api/v1/sessions", json={**fresh, "servers": [{"serverId": "", "role": "pivot"}]})
        check("session-empty-host", empty_host.status_code == 422)
        bad_proxy = c.post("/api/v1/sessions", json={**fresh, "proxyId": "px-missing"})
        check("session-unknown-proxy", bad_proxy.status_code == 422 and "px-missing" in bad_proxy.json()["detail"])
        check("session-unknown-nothing-saved", len(c.get("/api/v1/sessions").json()) == count)
        plain = c.post("/api/v1/sessions", json={**fresh, "serverId": "", "proxyId": ""})
        check("session-without-server-or-proxy", plain.status_code == 200 and plain.json()["servers"] == [])
        check("session-without-server-delete", c.delete(f"/api/v1/sessions/{plain.json()['id']}").status_code == 204)
        attached = c.get(f"/api/v1/sessions/{sid}/servers").json()
        bad_attach = c.post(f"/api/v1/sessions/{sid}/servers", json={"serverId": "srv-missing", "role": "execution"})
        check("attach-unknown-server", bad_attach.status_code == 422 and "srv-missing" in bad_attach.json()["detail"])
        check("attach-unknown-nothing-saved", c.get(f"/api/v1/sessions/{sid}/servers").json() == attached)

        # files: proxied upload -> streamed download -> delete
        r = c.post(f"/api/v1/sessions/{sid}/files", files={"file": ("t.txt", b"hello", "text/plain")})
        check("file-upload", r.status_code == 200 and r.json()["filename"] == "t.txt")
        fid = r.json()["id"]
        check("file-list", any(f["id"] == fid for f in c.get(f"/api/v1/sessions/{sid}/files").json()))
        dl = c.get(f"/api/v1/files/{fid}", follow_redirects=False)
        check("file-download", dl.status_code == 200 and dl.content == b"hello"
              and "attachment" in dl.headers.get("content-disposition", ""))
        check("file-delete", c.delete(f"/api/v1/files/{fid}").status_code == 204)

        # reports: create enqueues async generation (worker not running in test -> stays generating)
        r = c.post(f"/api/v1/sessions/{sid}/reports", json={"title": "Q3 report", "formats": ["json"]})
        check("report-create", r.status_code == 200 and r.json()["status"] == "generating")
        repid = r.json()["id"]
        check("report-get", c.get(f"/api/v1/reports/{repid}").status_code == 200)
        check("report-list", len(c.get(f"/api/v1/sessions/{sid}/reports").json()) >= 1)
        check("report-delete", c.delete(f"/api/v1/reports/{repid}").status_code == 204)
        listed = len(c.get(f"/api/v1/sessions/{sid}/reports").json())
        bad_format = c.post(f"/api/v1/sessions/{sid}/reports", json={"title": "Q3 report", "formats": ["json", "docx"]})
        check("report-unknown-format", bad_format.status_code == 422)
        check("report-unknown-format-nothing-saved", len(c.get(f"/api/v1/sessions/{sid}/reports").json()) == listed)

        # run lifecycle
        c.portal.call(_set_running, rid)
        check("run-pause", c.post(f"/api/v1/runs/{rid}/pause").status_code == 200)
        check("run-resume", c.post(f"/api/v1/runs/{rid}/resume").status_code == 200)
        check("run-stop", c.post(f"/api/v1/runs/{rid}/stop").status_code == 200)

        # browser control handoff (publishes the owner to the browser channel)
        rbc = c.post(f"/api/v1/sessions/{sid}/browser/control", json={"owner": "operator"})
        check("browser-control", rbc.status_code == 200 and rbc.json()["owner"] == "operator")
        check("browser-start-owner", c.post(f"/api/v1/sessions/{sid}/browser/start").json()["owner"] == "operator")
        c.post(f"/api/v1/sessions/{sid}/browser/control", json={"owner": "agent"})
        browser_control = f"/api/v1/sessions/{sid}/browser/control"
        c.post(browser_control, json={"owner": "operator", "claim": "a"})
        kept = c.post(browser_control, json={"owner": "agent", "claim": "b", "ifHeld": True})
        check("browser-control-other-claim", kept.json()["owner"] == "operator")
        c.post(browser_control, json={"owner": "agent", "claim": "a", "ifHeld": True})
        late = c.post(browser_control, json={"owner": "operator", "claim": "a"})
        check("browser-control-late-take", late.json()["owner"] == "agent")
        check("browser-start-released", c.post(f"/api/v1/sessions/{sid}/browser/start").json()["owner"] == "agent")

        # WebSocket chat round-trip (REST publish -> WS receive)
        with c.websocket_connect(f"/api/v1/ws/chat/{rid}") as ws:
            time.sleep(0.3)
            c.post(f"/api/v1/runs/{rid}/chat", json={"text": "ping over ws"})
            msg = ws.receive_json()
            check("ws-chat-roundtrip", msg.get("role") == "operator" and msg.get("text") == "ping over ws")
        c.portal.call(background.drain)
        check("chat-tasks-drained", not c.portal.call(_pending_count))

    # WS auth guard: no cookie -> connection refused
    fresh = TestClient(app)
    with fresh:
        try:
            with fresh.websocket_connect(f"/api/v1/ws/events/{rid}"):
                check("ws-auth-guard", False)
        except Exception:
            check("ws-auth-guard", True)
        try:
            with fresh.websocket_connect(f"/api/v1/ws/browser/{sid}"):
                check("ws-browser-auth-guard", False)
        except WebSocketDisconnect as e:
            check("ws-browser-auth-guard", e.code == 4401)

    assert not failures, f"failed checks: {failures}"
