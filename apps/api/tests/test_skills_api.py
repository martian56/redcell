"""Skills management API: list, detail, save, enable or disable, and reset."""

import asyncio
from urllib.parse import quote

from app.main import app  # noqa: E402
from fastapi.testclient import TestClient
from redcell_core import seed
from redcell_core.db import engine, session_scope
from redcell_core.models import SkillRecord
from redcell_core.repositories import skills as skills_repo
from redcell_core.skills import clear_cache
from sqlalchemy import delete

SQLI = "SQL injection testing"
BASE = "/api/v1/skills"


async def _boot():
    await seed.bootstrap()
    async with session_scope() as s:
        await s.execute(delete(SkillRecord))
    await engine.dispose()
    clear_cache()


async def _effective_names():
    async with session_scope() as s:
        return [k.name for k in await skills_repo.effective(s)]


def _login(c: TestClient):
    r = c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"})
    assert r.status_code == 200


def _url(name: str) -> str:
    return f"{BASE}/{quote(name)}"


def _doc(name: str | None = "Widget audit", kinds: str = "general", body: str = "Check every widget.") -> str:
    head = f"name: {name}\n" if name is not None else ""
    return (f"---\n{head}description: Audit widgets.\nkinds: {kinds}\n"
            f"keywords: widget, gadget\n---\n{body}\n")


def _by_name(rows):
    return {r["name"]: r for r in rows}


def test_skills_require_auth():
    asyncio.run(_boot())
    with TestClient(app) as c:
        assert c.get(BASE).status_code == 401
        assert c.get(_url(SQLI)).status_code == 401
        assert c.put(_url("Widget audit"), json={"body": _doc()}).status_code == 401
        assert c.patch(_url(SQLI), json={"enabled": False}).status_code == 401
        assert c.delete(_url(SQLI)).status_code == 401


def test_list_and_detail_builtin():
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        rows = c.get(BASE).json()
        assert len(rows) >= 10
        row = _by_name(rows)[SQLI]
        assert set(row) == {"name", "description", "kinds", "keywords", "source", "enabled",
                            "overridesBuiltin", "customized", "pluginId", "pluginName",
                            "pluginEnabled"}
        assert row["source"] == "builtin"
        assert row["enabled"] is True
        assert row["overridesBuiltin"] is False
        detail = c.get(_url(SQLI)).json()
        assert detail["body"].startswith("---")
        assert "name: SQL injection testing" in detail["body"]
        assert "tools" in detail and "publicTargetsOnly" in detail
        assert c.get(_url(SQLI.lower())).json()["name"] == SQLI
        assert c.get(_url("No such playbook")).status_code == 404


def test_new_playbook_cannot_take_the_command_of_another():
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        assert c.put(_url("Widget Audit"), json={"body": _doc("Widget Audit")}).status_code == 200
        r = c.put(_url("widget-audit"), json={"body": _doc("widget-audit")})
        assert r.status_code == 409
        assert "Widget Audit" in r.json()["detail"] and "/widget-audit" in r.json()["detail"]
        assert "widget-audit" not in _by_name(c.get(BASE).json())
        r = c.put(_url("Widget Audit"), json={"body": _doc("Widget Audit", body="Check them twice.")})
        assert r.status_code == 200 and "Check them twice." in r.json()["body"]
        assert c.put(_url("widget audit"), json={"body": _doc("widget audit")}).status_code == 200

        # A built-in playbook that is turned off keeps its command, and it can still be replaced.
        assert c.patch(_url(SQLI), json={"enabled": False}).status_code == 200
        taken = "sql-injection-testing"
        assert c.put(_url(taken), json={"body": _doc(taken)}).status_code == 409
        assert c.put(_url(SQLI), json={"body": _doc(SQLI)}).status_code == 200


def test_create_custom_then_delete():
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        r = c.put(_url("Widget audit"), json={"body": _doc()})
        assert r.status_code == 200, r.text
        out = r.json()
        assert out["source"] == "custom"
        assert out["customized"] is True
        assert out["overridesBuiltin"] is False
        assert out["kinds"] == ["general"]
        assert "Widget audit" in _by_name(c.get(BASE).json())

        r = c.put(_url("Widget audit"), json={"body": _doc(body="Second version.")})
        assert r.status_code == 200
        assert "Second version." in c.get(_url("Widget audit")).json()["body"]

        assert c.delete(_url("Widget audit")).status_code == 204
        assert c.get(_url("Widget audit")).status_code == 404
        assert c.delete(_url("Widget audit")).status_code == 404


def test_put_without_name_uses_path():
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        r = c.put(_url("Widget audit"), json={"body": _doc(name=None)})
        assert r.status_code == 200, r.text
        assert r.json()["name"] == "Widget audit"


def test_override_builtin_then_reset():
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        body = _doc(name=SQLI, kinds="network, general", body="Operator guidance only.")
        r = c.put(_url(SQLI), json={"body": body})
        assert r.status_code == 200, r.text
        assert r.json()["source"] == "custom"
        assert r.json()["overridesBuiltin"] is True
        assert sum(1 for row in c.get(BASE).json() if row["name"].lower() == SQLI.lower()) == 1

        assert c.delete(_url(SQLI)).status_code == 204
        restored = c.get(_url(SQLI)).json()
        assert restored["source"] == "builtin"
        assert restored["customized"] is False
        assert "Operator guidance only." not in restored["body"]


def test_disable_builtin_hides_it_from_runs_and_reset_restores():
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        r = c.patch(_url(SQLI), json={"enabled": False})
        assert r.status_code == 200, r.text
        assert r.json()["enabled"] is False
        assert r.json()["source"] == "builtin"
        assert r.json()["customized"] is True
        assert _by_name(c.get(BASE).json())[SQLI]["enabled"] is False
        assert SQLI not in c.portal.call(_effective_names)

        assert c.patch(_url(SQLI), json={"enabled": True}).json()["enabled"] is True
        assert c.get(_url(SQLI)).json()["customized"] is False
        assert c.delete(_url(SQLI)).status_code == 404

        c.patch(_url(SQLI), json={"enabled": False})
        assert c.delete(_url(SQLI)).status_code == 204
        assert c.get(_url(SQLI)).json()["enabled"] is True
        assert SQLI in c.portal.call(_effective_names)


def test_disable_custom_keeps_body():
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        c.put(_url("Widget audit"), json={"body": _doc()})
        r = c.patch(_url("Widget audit"), json={"enabled": False})
        assert r.json()["enabled"] is False
        assert "Check every widget." in r.json()["body"]
        assert c.patch(_url("Widget audit"), json={"enabled": True}).json()["source"] == "custom"


def test_patch_unknown_is_404():
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        assert c.patch(_url("No such playbook"), json={"enabled": False}).status_code == 404


def test_delete_untouched_builtin_is_404():
    asyncio.run(_boot())
    with TestClient(app) as c:
        _login(c)
        assert c.delete(_url(SQLI)).status_code == 404


def test_put_validation_failures():
    asyncio.run(_boot())
    cases = [
        ("Widget audit", "plain text, no frontmatter", "frontmatter block"),
        ("Widget audit", _doc(name="Something else"), "does not match"),
        ("Widget audit", _doc(kinds="network, web"), "unknown kinds: web"),
        ("Widget audit", _doc(body=""), "body after the frontmatter is empty"),
        ("Widget audit", _doc(body="x" * (1024 * 1024 + 1)), "larger than 1 MB"),
        ("..bad", _doc(name=None), "name must be"),
        ("bad name ", _doc(name=None), "name must be"),
    ]
    with TestClient(app) as c:
        _login(c)
        for name, body, message in cases:
            r = c.put(_url(name), json={"body": body})
            assert r.status_code == 422, (name, r.text)
            assert message in r.json()["detail"], (name, r.json())
        assert c.put(_url("Widget audit"), json={}).status_code == 422
        assert c.get(_url("Widget audit")).status_code == 404
