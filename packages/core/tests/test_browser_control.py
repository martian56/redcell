"""Browser control follows the claim that took it, whatever order the requests arrive in."""

import uuid

import pytest
import redis.asyncio as redis
from redcell_core import steer
from redcell_core.config import settings


@pytest.fixture(autouse=True)
async def _fresh_redis(monkeypatch):
    client = redis.from_url(settings.redis_url, decode_responses=True)
    monkeypatch.setattr(steer, "_r", client)
    yield
    await client.aclose()


@pytest.fixture
def sid() -> str:
    return f"ses-{uuid.uuid4().hex}"


async def test_a_late_take_does_not_undo_its_release(sid):
    assert await steer.set_browser_owner(sid, "agent", "a", if_held=True) == "agent"
    assert await steer.set_browser_owner(sid, "operator", "a") == "agent"
    assert await steer.get_browser_owner(sid) == "agent"


async def test_leaving_releases_only_the_claim_that_holds_control(sid):
    await steer.set_browser_owner(sid, "operator", "a")
    await steer.set_browser_owner(sid, "operator", "b")
    assert await steer.set_browser_owner(sid, "agent", "a", if_held=True) == "operator"
    assert await steer.get_browser_owner(sid) == "operator"
    assert await steer.set_browser_owner(sid, "agent", "b", if_held=True) == "agent"
    assert await steer.get_browser_owner(sid) == "agent"


async def test_the_release_button_works_for_any_holder_and_cancels_the_pending_take(sid):
    await steer.set_browser_owner(sid, "operator", "a")
    assert await steer.set_browser_owner(sid, "agent", "b") == "agent"
    assert await steer.set_browser_owner(sid, "operator", "b") == "agent"
    assert await steer.get_browser_owner(sid) == "agent"


async def test_requests_without_a_claim_always_apply(sid):
    assert await steer.set_browser_owner(sid, "operator") == "operator"
    assert await steer.set_browser_owner(sid, "agent", if_held=True) == "operator"
    assert await steer.set_browser_owner(sid, "agent") == "agent"
    assert await steer.set_browser_owner(sid, "operator") == "operator"
    assert await steer.get_browser_owner(sid) == "operator"


async def test_a_failed_write_is_reported(sid, monkeypatch):
    class _Down:
        async def eval(self, *_args):
            raise ConnectionError

    monkeypatch.setattr(steer, "_r", _Down())
    assert await steer.set_browser_owner(sid, "operator", "a") is None


async def test_browser_state_tracks_the_holding_claim(sid):
    assert await steer.get_browser_state(sid) == ("agent", None)
    assert await steer.set_browser_state(sid, "operator", "a", login_id="login-1") == ("operator", "a")
    assert await steer.get_browser_state(sid) == ("operator", "a")
    assert await steer.set_browser_state(sid, "operator", "b", login_id="login-2") == ("operator", "b")
    assert await steer.set_browser_state(sid, "agent", "a", if_held=True) == ("operator", "b")
    assert await steer.set_browser_state(sid, "agent", "b", if_held=True) == ("agent", None)
    assert await steer.get_browser_state(sid) == ("agent", None)


async def test_release_browser_for_login_releases_only_that_logins_claims_and_blocks_late_takes():
    sid1 = f"ses-{uuid.uuid4().hex}"
    sid2 = f"ses-{uuid.uuid4().hex}"
    sid3 = f"ses-{uuid.uuid4().hex}"
    login1 = f"login-{uuid.uuid4().hex}"
    login2 = f"login-{uuid.uuid4().hex}"

    assert await steer.set_browser_state(sid1, "operator", "a1", login_id=login1) == ("operator", "a1")
    assert await steer.set_browser_state(sid2, "operator", "a2", login_id=login1) == ("operator", "a2")
    assert await steer.set_browser_state(sid3, "operator", login_id=login1) == ("operator", None)
    assert await steer.set_browser_state(sid2, "operator", "b2", login_id=login2) == ("operator", "b2")

    released = await steer.release_browser_for_login(login1)
    assert set(released) == {sid1, sid3}
    assert await steer.get_browser_state(sid1) == ("agent", None)
    assert await steer.get_browser_state(sid3) == ("agent", None)
    assert await steer.get_browser_state(sid2) == ("operator", "b2")

    assert await steer.set_browser_state(sid1, "operator", "late", login_id=login1) == ("agent", None)
    assert await steer.get_browser_state(sid1) == ("agent", None)
    assert await steer.set_browser_state(sid1, "operator", "c1", login_id=login2) == ("operator", "c1")
