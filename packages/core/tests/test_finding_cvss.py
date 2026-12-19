"""A finding's severity label agrees with its CVSS score (issue #453)."""

import pytest
from redcell_core.bus import Bus
from redcell_core.cvss import band, base_score, rate
from redcell_core.db import session_scope
from redcell_core.engine.runner import LiveRunner
from redcell_core.repositories import findings as findings_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import sessions as sessions_repo


class TestBand:
    @pytest.mark.parametrize("score,label", [
        (0.0, "info"), (0.1, "low"), (3.9, "low"), (4.0, "medium"), (6.9, "medium"),
        (7.0, "high"), (8.9, "high"), (9.0, "critical"), (10.0, "critical"),
    ])
    def test_bands(self, score, label):
        assert band(score) == label


class TestBaseScore:
    @pytest.mark.parametrize("vector,score", [
        ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H", 9.8),
        ("CVSS:3.1/AV:N/AC:L/PR:N/UI:R/S:C/C:L/I:L/A:N", 6.1),
        ("CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:N/A:N", 6.5),
        ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:N", 9.1),
        ("CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:C/C:H/I:H/A:H", 9.9),
        ("CVSS:3.0/AV:L/AC:H/PR:H/UI:R/S:U/C:L/I:N/A:N", 1.8),
        ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:N", 0.0),
        ("cvss:3.1/av:n/ac:l/pr:n/ui:n/s:u/c:h/i:h/a:h", 9.8),
    ])
    def test_known_vectors(self, vector, score):
        assert base_score(vector) == score

    @pytest.mark.parametrize("vector", [
        None, "", "AV:N/AC:L", "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:H/VA:H/SC:N/SI:N/SA:N",
        "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H", "CVSS:3.1/AV:X/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H",
    ])
    def test_unusable_vectors(self, vector):
        assert base_score(vector) is None


class TestRate:
    def test_score_decides_the_label(self):
        r = rate("high", 9.8)
        assert (r.severity, r.cvss) == ("critical", 9.8)
        assert r.notes and "high to critical" in r.notes[0]

    def test_label_lowered_when_score_says_so(self):
        r = rate("high", 6.1)
        assert (r.severity, r.cvss) == ("medium", 6.1)

    def test_consistent_input_is_left_alone(self):
        r = rate("medium", 6.5)
        assert (r.severity, r.cvss, r.notes) == ("medium", 6.5, [])

    def test_vector_corrects_the_score(self):
        r = rate("high", 7.5, "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H")
        assert (r.severity, r.cvss) == ("critical", 9.8)
        assert any("7.5 to 9.8" in n for n in r.notes)

    def test_bad_vector_falls_back_to_the_score(self):
        r = rate("low", 7.2, "CVSS:3.1/AV:N")
        assert (r.severity, r.cvss) == ("high", 7.2)

    def test_no_score_uses_the_label_default(self):
        assert (rate("high").severity, rate("high").cvss) == ("high", 8.0)
        assert (rate("critical", 0).severity, rate("critical", 0).cvss) == ("critical", 9.5)
        assert rate("info").cvss == 0.0
        assert rate("bogus").severity == "info"

    def test_score_is_clamped_and_parsed(self):
        assert rate("low", "12").cvss == 10.0
        assert rate("low", "9.1").severity == "critical"
        assert rate("high", "n/a").cvss == 8.0


@pytest.mark.asyncio
async def test_record_finding_stores_a_consistent_label_and_tells_the_agent():
    async with session_scope() as s:
        ses = await sessions_repo.create(s, {"name": "CvssT", "client": "C",
                                             "scope": ["*.t"], "targets": ["https://t"]})
        run = await runs_repo.create(s, {"session_id": ses.id, "name": "r", "status": "running",
                                         "phase": "Reconnaissance", "model": "kimi-k3"})
        sid, rid = ses.id, run.id

    r = LiveRunner(Bus("redis://127.0.0.1:1"), rid)
    await r.bus.connect()
    r.session_id = sid
    r.kind = "network"

    res = await r._record_finding({"title": "Unauth RCE", "severity": "high", "cvss": 9.8,
                                   "location": "https://t/cmd"})
    assert res["severity"] == "critical" and "adjusted" in res
    plain = await r._record_finding({"title": "IDOR", "severity": "medium", "cvss": 6.5,
                                     "location": "https://t/api/users"})
    assert "adjusted" not in plain
    vec = await r._record_finding({"title": "SQLi", "severity": "medium", "cvss": 5.0,
                                   "cvss_vector": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:N",
                                   "location": "https://t/login"})
    assert vec["cvss"] == 9.1 and vec["severity"] == "critical"

    async with session_scope() as s:
        rows = {f.title: f for f in await findings_repo.list_for_session(s, sid)}
    assert (rows["Unauth RCE"].severity, rows["Unauth RCE"].cvss) == ("critical", 9.8)
    assert (rows["IDOR"].severity, rows["IDOR"].cvss) == ("medium", 6.5)
    assert (rows["SQLi"].severity, rows["SQLi"].cvss) == ("critical", 9.1)

    from redcell_core.models import Finding
    from redcell_core.models import Run as _Run
    from redcell_core.models import Session as _Session
    from sqlalchemy import delete
    async with session_scope() as s:
        await s.execute(delete(Finding).where(Finding.session_id == sid))
        await s.execute(delete(_Run).where(_Run.session_id == sid))
        await s.execute(delete(_Session).where(_Session.id == sid))
