import asyncio
from types import SimpleNamespace

import pytest
from redcell_core.engine.run import vpn as run_vpn
from redcell_core.engine.run.vpn import VpnMixin


class _Backend:
    name = "redcell-exec-ses"

    def __init__(self, mounts=None):
        self.mounts = mounts or []


class _Tunnel:
    tunnel_ip = "10.10.14.7"

    def __init__(self):
        self.spec = SimpleNamespace(profile_id="vpn-1")

    async def healthy(self):
        return True, ""

    def state(self):
        return {}


class _Keeper:
    def __init__(self, kept):
        self.kept, self.discarded = kept, []
        self.lock = asyncio.Lock()

    def take(self, session_id):
        return self.kept

    def session_lock(self, session_id):
        return self.lock

    def clear_pending_disconnect(self, session_id):
        pass

    async def discard(self, kept, reason):
        self.discarded.append(kept)


class _Runner(VpnMixin):
    session_id, run_id = "ses", "run"

    def __init__(self, backend):
        self.backend = backend
        self._vpn_spec = SimpleNamespace(profile_id="vpn-1")
        self._listener_tasks = []

    async def _save_vpn_state(self, state):
        pass

    async def _event(self, source, typ, text):
        pass


@pytest.mark.parametrize(("kept_mounts", "wanted", "reused"), [
    ([], [], True),
    (["/srv/a:/src:ro"], ["/srv/a:/src:ro"], False),
    (["/srv/a:/src:ro"], ["/srv/b:/src:ro"], False),
    (["/srv/a:/src:ro"], [], False),
    ([], ["/srv/a:/src:ro"], False)])
def test_a_kept_container_is_reused_only_without_a_mounted_folder(monkeypatch, kept_mounts, wanted, reused):
    old, new = _Backend(kept_mounts), _Backend(wanted)
    keeper = _Keeper(SimpleNamespace(backend=old, tunnel=_Tunnel(), open_tasks=lambda: []))
    monkeypatch.setattr(run_vpn, "get_vpn_keeper", lambda: keeper)

    async def adopt():
        runner = _Runner(new)
        adopted = await runner._adopt_kept_vpn()
        for task in runner._listener_tasks:
            task.cancel()
        return adopted, runner.backend

    adopted, backend = asyncio.run(adopt())
    assert adopted is reused
    assert backend is (old if reused else new)
    assert len(keeper.discarded) == (0 if reused else 1)
