import asyncio
import base64
import secrets

from app.main import app  # noqa: E402
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.crypto import decrypt
from redcell_core.db import engine, session_scope
from redcell_core.engine import vpn as vpn_engine
from redcell_core.repositories import vpn_profiles as vpn_repo
from sqlalchemy import event

PASSWORD = secrets.token_hex(12)
NEW_PASSWORD = secrets.token_hex(12)
CA = "-----BEGIN CERTIFICATE-----\nMIIBszCCAVmgAwIBAgIUQ\n-----END CERTIFICATE-----"
OVPN = (f"client\ndev tun\nproto udp\nremote 10.20.30.40 1194\nauth-user-pass\nscript-security 2\n"
        f"up /etc/openvpn/update-resolv-conf\n<ca>\n{CA}\n</ca>\n")
WG_PRIV = base64.b64encode(b"\x05" * 32).decode()
WG = (f"[Interface]\nPrivateKey = {WG_PRIV}\nAddress = 10.66.0.2/32\nPostUp = id\n\n[Peer]\n"
      f"PublicKey = {base64.b64encode(b'\x06' * 32).decode()}\nAllowedIPs = 10.66.0.0/24\n"
      "Endpoint = 198.51.100.7:51820\n")


async def _boot():
    await seed.bootstrap()
    await engine.dispose()


async def _stored(vid):
    async with session_scope() as s:
        row = await vpn_repo.get(s, vid)
        return (row.config_ref, row.secret_ref, decrypt(row.config_ref), decrypt(row.secret_ref))


def _login(c):
    assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200


def _proxy(c):
    return c.post("/api/v1/proxies", json={"label": "p", "url": "http://p:8080", "kind": "http",
                                           "auth": "open"}).json()["id"]


def test_vpn_profile_crud_encrypts_and_never_returns_secrets():
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.get("/api/v1/vpn-profiles").status_code == 401
        _login(c)
        r = c.post("/api/v1/vpn-profiles", json={"name": "htb", "config": OVPN})
        assert r.status_code == 422 and "username and password" in r.json()["detail"]
        r = c.post("/api/v1/vpn-profiles", json={"name": "htb", "config": OVPN, "username": "op",
                                                 "password": PASSWORD})
        assert r.status_code == 200
        body = r.json()
        vid = body["id"]
        assert body["kind"] == "openvpn" and body["username"] == "op" and body["hasPassword"] is True
        assert body["summary"]["remoteHost"] == "10.20.30.40" and body["summary"]["remotePort"] == 1194
        assert body["summary"]["hasInlineCerts"] is True and body["summary"]["needsCredentials"] is True
        assert any("Removed 'up'" in w for w in body["summary"]["warnings"])
        assert body["status"] == "unchecked"
        raw = r.text
        assert PASSWORD not in raw and "BEGIN CERTIFICATE" not in raw and "config" not in body
        config_ref, secret_ref, config, password = c.portal.call(_stored, vid)
        assert "BEGIN CERTIFICATE" not in config_ref and PASSWORD not in secret_ref
        assert password == PASSWORD and "update-resolv-conf" not in config and "script-security" not in config

        listed = c.get("/api/v1/vpn-profiles").json()
        assert any(p["id"] == vid for p in listed) and PASSWORD not in c.get("/api/v1/vpn-profiles").text
        assert c.get(f"/api/v1/vpn-profiles/{vid}").json()["name"] == "htb"

        r = c.patch(f"/api/v1/vpn-profiles/{vid}", json={"name": "HTB EU"})
        assert r.status_code == 200 and r.json()["name"] == "HTB EU"
        r = c.patch(f"/api/v1/vpn-profiles/{vid}", json={"password": NEW_PASSWORD})
        assert r.status_code == 200 and r.json()["status"] == "unchecked"
        assert c.portal.call(_stored, vid)[3] == NEW_PASSWORD
        r = c.patch(f"/api/v1/vpn-profiles/{vid}", json={"username": ""})
        assert r.status_code == 422
        r = c.patch(f"/api/v1/vpn-profiles/{vid}", json={"config": OVPN + "plugin /x.so\n"})
        assert r.status_code == 422 and "plugin" in r.json()["detail"]
        r = c.patch(f"/api/v1/vpn-profiles/{vid}", json={"config": OVPN.replace("10.20.30.40", "10.9.9.9")})
        assert r.status_code == 200 and r.json()["summary"]["remoteHost"] == "10.9.9.9"
        assert c.portal.call(_stored, vid)[3] == NEW_PASSWORD

        r = c.post("/api/v1/vpn-profiles", json={"name": "wg", "config": WG})
        assert r.status_code == 200 and r.json()["kind"] == "wireguard"
        wid = r.json()["id"]
        assert WG_PRIV not in r.text and r.json()["hasPassword"] is False
        assert WG_PRIV not in c.portal.call(_stored, wid)[0] and WG_PRIV in c.portal.call(_stored, wid)[2]
        r = c.post("/api/v1/vpn-profiles", json={"name": "bad", "config": "[Interface]\nPreUp = id\n"})
        assert r.status_code == 422
        r = c.post("/api/v1/vpn-profiles", json={"name": "bad", "config": "client\nremote a 1\nca /etc/ca.crt\n"})
        assert r.status_code == 422 and "points to a file" in r.json()["detail"]
        assert c.post("/api/v1/vpn-profiles", json={"name": " ", "config": WG}).status_code == 422

        assert c.delete(f"/api/v1/vpn-profiles/{wid}").status_code == 204
        assert c.get(f"/api/v1/vpn-profiles/{wid}").status_code == 404
        assert c.delete(f"/api/v1/vpn-profiles/{vid}").status_code == 204


def test_session_takes_a_proxy_or_a_vpn_but_never_both():
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        vid = c.post("/api/v1/vpn-profiles", json={"name": "wg", "config": WG}).json()["id"]
        pid = _proxy(c)
        base = {"name": "S", "client": "C", "scope": ["10.66.0.0/24"], "targets": ["10.66.0.1"]}
        r = c.post("/api/v1/sessions", json={**base, "proxyId": pid, "vpnProfileId": vid})
        assert r.status_code == 422 and r.json()["detail"].startswith("Choose either an egress proxy or a VPN")
        r = c.post("/api/v1/sessions", json={**base, "vpnProfileId": "vpn-nope"})
        assert r.status_code == 422
        r = c.post("/api/v1/sessions", json={**base, "kind": "mobile", "vpnProfileId": vid})
        assert r.status_code == 422 and "mobile" in r.json()["detail"]
        r = c.post("/api/v1/sessions", json={**base, "vpnProfileId": vid})
        assert r.status_code == 200
        sid = r.json()["id"]
        assert r.json()["vpnProfileId"] == vid and r.json()["proxyId"] is None
        assert c.get(f"/api/v1/vpn-profiles/{vid}").json()["sessions"] == 1

        r = c.patch(f"/api/v1/sessions/{sid}", json={"proxyId": pid})
        assert r.status_code == 422
        r = c.patch(f"/api/v1/sessions/{sid}", json={"proxyId": pid, "vpnProfileId": None})
        assert r.status_code == 200 and r.json()["proxyId"] == pid and r.json()["vpnProfileId"] is None
        r = c.patch(f"/api/v1/sessions/{sid}", json={"name": "renamed"})
        assert r.status_code == 200 and r.json()["proxyId"] == pid
        r = c.patch(f"/api/v1/sessions/{sid}", json={"vpnProfileId": vid, "proxyId": None})
        assert r.status_code == 200 and r.json()["vpnProfileId"] == vid and r.json()["proxyId"] is None

        r = c.delete(f"/api/v1/vpn-profiles/{vid}")
        assert r.status_code == 409 and "1 session uses this VPN profile" in r.json()["detail"]

        r = c.post(f"/api/v1/sessions/{sid}/vpn/reconnect")
        assert r.status_code == 409 and "Start or resume a run" in r.json()["detail"]
        c.delete(f"/api/v1/sessions/{sid}")
        assert c.delete(f"/api/v1/vpn-profiles/{vid}").status_code == 204
        c.delete(f"/api/v1/proxies/{pid}")


def test_test_connection_reports_and_records_the_result(monkeypatch):
    calls = []

    async def fake_test(spec, *, image, server=None, server_secret=None, timeout=45.0):
        calls.append((spec, image, server))
        if spec.name == "good":
            return {"ok": True, "status": "connected", "interface": "rcwg0", "tunnel_ip": "10.66.0.2",
                    "routes": ["10.66.0.0/24"], "output": "WireGuard connected on rcwg0"}
        return {"ok": False, "status": "failed", "error": "WireGuard did not complete a handshake", "output": ""}

    monkeypatch.setattr(vpn_engine, "test_profile", fake_test)
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        good = c.post("/api/v1/vpn-profiles", json={"name": "good", "config": WG}).json()["id"]
        bad = c.post("/api/v1/vpn-profiles", json={"name": "bad", "config": WG}).json()["id"]
        r = c.post(f"/api/v1/vpn-profiles/{good}/test")
        assert r.status_code == 200
        assert r.json() == {"ok": True, "status": "connected", "interface": "rcwg0", "tunnelIp": "10.66.0.2",
                            "routes": ["10.66.0.0/24"], "output": "WireGuard connected on rcwg0", "error": None}
        assert calls[-1][0].config.startswith("[Interface]") and calls[-1][2] is None
        prof = c.get(f"/api/v1/vpn-profiles/{good}").json()
        assert prof["status"] == "connected" and prof["tunnelIp"] == "10.66.0.2" and prof["lastCheck"]
        r = c.post(f"/api/v1/vpn-profiles/{bad}/test", json={"serverId": "srv-nope"})
        assert r.status_code == 404
        r = c.post(f"/api/v1/vpn-profiles/{bad}/test", json={})
        assert r.json()["ok"] is False and "handshake" in r.json()["error"]
        prof = c.get(f"/api/v1/vpn-profiles/{bad}").json()
        assert prof["status"] == "failed" and "handshake" in prof["lastError"]
        for vid in (good, bad):
            c.delete(f"/api/v1/vpn-profiles/{vid}")


def test_test_connection_in_sim_mode_says_why_nothing_ran():
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        vid = c.post("/api/v1/vpn-profiles", json={"name": "sim", "config": WG}).json()["id"]
        r = c.post(f"/api/v1/vpn-profiles/{vid}/test")
        assert r.json()["ok"] is False and "Live execution is off" in r.json()["error"]
        c.delete(f"/api/v1/vpn-profiles/{vid}")


async def _set_vpn_state(sid, state):
    from redcell_core.repositories import sessions as sessions_repo
    async with session_scope() as s:
        await sessions_repo.update(s, sid, {"vpn_state": state})


def test_a_profile_names_only_the_sessions_that_hold_its_tunnel_now():
    async def saved_result(vid):
        from redcell_core.repositories import vpn_profiles as vpn_repo
        async with session_scope() as s:
            await vpn_repo.record_status(s, vid, status="connected", tunnel_ip="10.66.0.9")

    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        vid = c.post("/api/v1/vpn-profiles", json={"name": "wg", "config": WG}).json()["id"]
        other = c.post("/api/v1/vpn-profiles", json={"name": "other", "config": WG}).json()["id"]
        base = {"client": "C", "scope": ["10.66.0.0/24"], "targets": ["10.66.0.1"], "vpnProfileId": vid}
        holder = c.post("/api/v1/sessions", json={**base, "name": "Holder"}).json()["id"]
        idle = c.post("/api/v1/sessions", json={**base, "name": "Idle"}).json()["id"]
        c.portal.call(saved_result, vid)

        def held(profile_id):
            one = c.get(f"/api/v1/vpn-profiles/{profile_id}").json()
            row = next(p for p in c.get("/api/v1/vpn-profiles").json() if p["id"] == profile_id)
            assert row["connectedSessions"] == one["connectedSessions"]
            return one["connectedSessions"]

        assert c.get(f"/api/v1/vpn-profiles/{vid}").json()["status"] == "connected"
        assert held(vid) == []
        state = {"profile_id": vid, "tunnel_ip": "10.66.0.2", "routes": ["10.66.0.0/24"]}
        c.portal.call(_set_vpn_state, holder, {**state, "status": "connected"})
        c.portal.call(_set_vpn_state, idle, {**state, "status": "disconnected"})
        assert held(vid) == [{"id": holder, "name": "Holder", "tunnelIp": "10.66.0.2", "routes": ["10.66.0.0/24"]}]
        assert held(other) == []
        c.portal.call(_set_vpn_state, holder, {**state, "status": "reconnecting"})
        assert held(vid) == []

        for sid in (holder, idle):
            c.delete(f"/api/v1/sessions/{sid}")
        for pid in (vid, other):
            c.delete(f"/api/v1/vpn-profiles/{pid}")


def test_listing_profiles_runs_the_same_number_of_queries_for_any_number_of_profiles():
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)

        def profile(name):
            return c.post("/api/v1/vpn-profiles", json={"name": name, "config": WG}).json()["id"]

        def session(name, vid, status, tunnel=None):
            sid = c.post("/api/v1/sessions", json={"name": name, "client": "C", "scope": ["10.66.0.0/24"],
                                                   "targets": ["10.66.0.1"], "vpnProfileId": vid}).json()["id"]
            c.portal.call(_set_vpn_state, sid, {"profile_id": tunnel or vid, "status": status, "tunnel_ip": "10.66.0.2",
                                                "routes": []})
            return sid

        def listed():
            statements = []

            def count(conn, cursor, statement, *args):
                statements.append(statement)

            event.listen(engine.sync_engine, "before_cursor_execute", count)
            try:
                rows = c.get("/api/v1/vpn-profiles").json()
            finally:
                event.remove(engine.sync_engine, "before_cursor_execute", count)
            return {p["id"]: p for p in rows}, len(statements)

        first = profile("first")
        sids = [session("A", first, "connected")]
        rows, queries = listed()
        assert rows[first]["sessions"] == 1

        second, unused = profile("second"), profile("unused")
        sids += [session("B", second, "connected"), session("C", second, "connected"),
                 session("D", second, "disconnected"), session("E", first, "connected", tunnel=second)]
        rows, queries_for_more = listed()
        assert queries_for_more == queries
        assert [rows[vid]["sessions"] for vid in (first, second, unused)] == [2, 3, 0]
        held = {vid: [s["name"] for s in rows[vid]["connectedSessions"]] for vid in (first, second, unused)}
        assert held == {first: ["A"], second: ["E", "C", "B"], unused: []}

        for sid in sids:
            c.delete(f"/api/v1/sessions/{sid}")
        for vid in (first, second, unused):
            c.delete(f"/api/v1/vpn-profiles/{vid}")


def test_disconnect_reconnect_and_release_of_a_kept_tunnel(monkeypatch):
    from app.routers import resources
    sent = []

    async def capture(channel, payload):
        sent.append((channel, payload))

    asyncio.run(_boot())
    with TestClient(app) as c:
        monkeypatch.setattr(resources.bus, "publish_json", capture)
        _login(c)
        vid = c.post("/api/v1/vpn-profiles", json={"name": "wg", "config": WG}).json()["id"]
        base = {"name": "S", "client": "C", "scope": ["10.66.0.0/24"], "targets": ["10.66.0.1"]}
        plain = c.post("/api/v1/sessions", json=base).json()["id"]
        assert c.post(f"/api/v1/sessions/{plain}/vpn/disconnect").status_code == 409
        sid = c.post("/api/v1/sessions", json={**base, "vpnProfileId": vid}).json()["id"]

        r = c.post(f"/api/v1/sessions/{sid}/vpn/disconnect")
        assert r.status_code == 200
        assert ("vpn:control", {"sessionId": sid, "action": "disconnect",
                                "reason": "the operator disconnected it"}) in sent

        assert c.post(f"/api/v1/sessions/{sid}/vpn/reconnect").status_code == 409
        c.portal.call(_set_vpn_state, sid, {"status": "connected", "profile_id": vid, "kept": True,
                                            "tunnel_ip": "10.66.0.2", "routes": []})
        r = c.post(f"/api/v1/sessions/{sid}/vpn/reconnect")
        assert r.status_code == 200 and r.json()["vpnState"]["kept"] is True
        assert ("vpn:control", {"sessionId": sid, "action": "reconnect"}) in sent

        sent.clear()
        c.patch(f"/api/v1/sessions/{sid}", json={"status": "archived"})
        assert sent and sent[-1][1]["action"] == "disconnect" and "archived" in sent[-1][1]["reason"]
        sent.clear()
        c.delete(f"/api/v1/sessions/{sid}")
        assert sent and sent[-1][1]["reason"] == "the session was deleted"
        c.delete(f"/api/v1/sessions/{plain}")
        c.delete(f"/api/v1/vpn-profiles/{vid}")
