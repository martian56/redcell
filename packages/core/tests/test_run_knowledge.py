import json

import pytest
from redcell_core.db import session_scope
from redcell_core.embedding_scores import LOCAL_LABEL, Embedding
from redcell_core.engine import embeddings
from redcell_core.engine.run import learning
from redcell_core.engine.runner import LiveRunner
from redcell_core.models import Decision, Finding, Loot
from redcell_core.models.memory import KnowledgeEntry
from redcell_core.repositories import decisions as decisions_repo
from redcell_core.repositories import events as events_repo
from redcell_core.repositories import findings as findings_repo
from redcell_core.repositories import loot as loot_repo
from redcell_core.repositories import memory as memory_repo
from redcell_core.repositories import runs as runs_repo
from redcell_core.repositories import settings as settings_repo
from sqlalchemy import delete, select
from test_objective_mode import ScriptLLM, _call, _cleanup, _drive, _msg, _session_run

SQLI = "Login forms on PHP apps that print MySQL errors were injectable with sqlmap error based payloads."
PITFALL = "Brute forcing a WordPress login wasted time because the lockout plugin answered every try the same way."


def _vector(*parts):
    return Embedding([*parts, *([0.0] * (3 - len(parts)))], LOCAL_LABEL)


def _lessons(*items):
    return _msg(_call("record_lessons", lessons=[
        {"text": text, "category": category, "tags": tags} for text, category, tags in items]))


async def _entries():
    async with session_scope() as s:
        return list((await s.scalars(select(KnowledgeEntry).order_by(KnowledgeEntry.created_at))).all())


async def _add(content, **data):
    async with session_scope() as s:
        return (await memory_repo.create_knowledge(s, {"content": content, **data})).id


async def _set_learning(on):
    async with session_scope() as s:
        row = await settings_repo.get(s)
        row.execution = {**(row.execution or {}), "learn_from_runs": on}


@pytest.fixture(autouse=True)
async def clean_knowledge():
    async def wipe():
        async with session_scope() as s:
            await s.execute(delete(KnowledgeEntry))

    await wipe()
    yield
    await wipe()


@pytest.fixture(autouse=True)
def vectors(monkeypatch):
    table = {}

    async def embed_text(text, target=None):
        return next((v for key, v in table.items() if key in text), None)

    async def no_network():
        raise AssertionError("a test tried to load the model library")

    monkeypatch.setattr(embeddings, "embed_text", embed_text)
    monkeypatch.setattr(embeddings, "load_litellm", no_network)
    return table


@pytest.fixture
async def session():
    sid, rid = await _session_run("Run a full assessment of the shop.")
    async with session_scope() as s:
        row = await decisions_repo.open(s, run_id=rid, session_id=sid, agent="web", tool="run_command",
                                        args='{"command": "sqlmap -u http://10.0.0.5/login"}')
        await decisions_repo.close(s, row.id, result_summary="parameter user is injectable", outcome="ok")
    yield sid, rid
    async with session_scope() as s:
        for model in (Decision, Finding, Loot):
            await s.execute(delete(model).where(model.session_id == sid))
    await _cleanup(sid)


def _runner(sid, rid, llm):
    r = LiveRunner(object(), rid)
    r.session_id, r.llm, r.run_name, r.kind = sid, llm, "shop", "network"
    r.scope = ["10.0.0.5"]
    r.events = []

    async def event(source, typ, text):
        r.events.append((source, typ, text))

    r._event = event
    return r


async def test_a_run_saves_its_lessons_with_where_they_came_from(session):
    sid, rid = session
    llm = ScriptLLM([_lessons((SQLI, "technique", ["PHP", "SQL injection"]), (PITFALL, "pitfall", ["wordpress"]))])
    r = _runner(sid, rid, llm)
    await r._learn_from_run()
    first, second = await _entries()
    assert (first.content, first.category, first.tags) == (SQLI, "technique", ["php", "sql-injection"])
    assert (first.source, first.source_sessions, first.external_id) == ("run", [sid], rid)
    assert first.confidence == memory_repo.LESSON_CONFIDENCE < 1.0
    assert first.embedding is None and second.category == "pitfall"
    assert r.events == [("orchestrator", "steer", "knowledge base: 2 new from this run, 0 confirmed again")]


async def test_the_model_reads_masked_data_inside_the_untrusted_markers(session):
    sid, rid = session
    async with session_scope() as s:
        await loot_repo.create(s, {"session_id": sid, "kind": "credential", "label": "db", "value": "carol:Tulip77x"})
        await findings_repo.create(s, {"session_id": sid, "run_id": rid, "title": "SQL injection in login",
                                       "severity": "high", "location": "http://10.0.0.5/login",
                                       "status": "verified"})
    llm = ScriptLLM([_lessons(("Reusing Tulip77x on the admin page gave full access to it.", "technique", []))])
    r = _runner(sid, rid, llm)
    await r._learn_from_run()
    messages, tools = llm.seen[0]
    assert tools == ["record_lessons"]
    record = messages[-1]["content"]
    assert f"[REDCELL:UNTRUSTED {r._nonce}]" in record and r._untrusted_directive() in messages[1]["content"]
    assert "SQL injection in login" in record and "sqlmap" in record
    assert "10.0.0.5" not in record
    assert await _entries() == []


async def test_a_captured_line_that_is_cut_short_leaves_no_part_in_the_record(session):
    sid, rid = session
    line = "Quarterly figures for the Meadowlark merger are kept in the vault"
    async with session_scope() as s:
        await loot_repo.create(s, {"session_id": sid, "kind": "file", "label": "note",
                                   "value": line + "\n" + "filler text " * 40})
        row = await decisions_repo.open(s, run_id=rid, session_id=sid, agent="web", tool="run_command",
                                        args="x" * 370 + " " + line)
        await decisions_repo.close(s, row.id, result_summary="y" * 230 + " " + line, outcome="ok")
    llm = ScriptLLM([_lessons()])
    await _runner(sid, rid, llm)._learn_from_run()
    record = llm.seen[0][0][-1]["content"]
    assert "x" * 370 + " [hidden]" in record and "y" * 230 + " [hidden]" in record
    assert "Quarterly" not in record


async def test_the_same_lesson_from_another_session_confirms_the_entry(session, vectors):
    sid, rid = session
    vectors["Login forms"] = _vector(1.0)
    vectors["Error messages"] = _vector(0.97, 0.243)
    kid = await _add(SQLI, source="run", source_sessions=["ses-earlier"], confidence=0.6, embedding=_vector(1.0))
    same = "Error messages from MySQL on PHP login forms pointed to an injection that sqlmap could use."
    for _ in range(2):
        await _runner(sid, rid, ScriptLLM([_lessons((same, "technique", []))]))._learn_from_run()
    [entry] = await _entries()
    assert entry.id == kid and entry.content == SQLI
    assert entry.source_sessions == ["ses-earlier", sid]
    assert entry.confidence == pytest.approx(0.7)


async def test_a_different_lesson_or_the_opposite_outcome_is_a_new_entry(session, vectors):
    sid, rid = session
    vectors["Login forms"] = _vector(1.0)
    vectors["Union payloads"] = _vector(0.8, 0.6)
    vectors["Error based"] = _vector(1.0)
    await _add(SQLI, embedding=_vector(1.0))
    await _runner(sid, rid, ScriptLLM([_lessons(
        ("Union payloads worked on PHP search pages once the column count was known.", "technique", []),
        ("Error based payloads did nothing on PHP login forms behind a filter.", "pitfall", []),
    )]))._learn_from_run()
    assert len(await _entries()) == 3


async def test_confidence_stops_at_one_and_text_matches_without_an_embedding(session):
    sid, rid = session
    await _add(SQLI, confidence=0.95)
    await _runner(sid, rid, ScriptLLM([_lessons((SQLI.upper().replace(".", " !"), "technique", []))]))._learn_from_run()
    [entry] = await _entries()
    assert entry.confidence == 1.0 and entry.source_sessions == [sid] and entry.source is None


@pytest.mark.parametrize("first, second, same", [
    ("On PHP forms, the filter accepted id=1 but rejected id!=1.",
     "On PHP forms, the filter accepted id!=1 but rejected id=1.", False),
    ("\u767b\u5f55\u9875\u9762\u5b58\u5728\u6ce8\u5165", "\u4e0a\u4f20\u76ee\u5f55\u53ef\u4ee5\u6267\u884c", False),
    ("...", " ! ", False),
    ("Use  sqlmap\nwith --level 5.", " use sqlmap with --LEVEL 5 !", True),
    ("\u767b\u5f55\u9875\u9762", "\u767b\u5f55\u9875\u9762", True),
])
async def test_only_the_same_words_and_operators_count_as_the_same_text(first, second, same):
    kid = await _add(first)
    async with session_scope() as s:
        found = await memory_repo.find_duplicate(s, second, None, "technique")
    assert (found.id if found else None) == (kid if same else None)


@pytest.mark.parametrize("stored, category, same", [
    ("pitfall", "technique", False), ("technique", "pitfall", False), ("pitfall", "pitfall", True),
    ("vulnerability", "technique", True), ("Pitfall", "pitfall", True), ("Pitfall", "technique", False),
])
async def test_the_same_text_with_the_opposite_outcome_is_not_a_duplicate(stored, category, same):
    kid = await _add(SQLI, category=stored)
    async with session_scope() as s:
        found = await memory_repo.find_duplicate(s, SQLI, None, category)
    assert (found.id if found else None) == (kid if same else None)


def _confirming(text, category, known):
    return _msg(_call("record_lessons", lessons=[
        {"text": text, "category": category, "tags": [], "confirms": known}]))


REWORDED = "PHP login pages that show database errors can be read out with an error based sqlmap run."


async def test_a_lesson_that_confirms_a_known_note_raises_it_without_a_new_row(session):
    sid, rid = session
    kid = await _add(SQLI, tags=["php"], source="run", source_sessions=["ses-earlier"], confidence=0.6)
    llm = ScriptLLM([_confirming(REWORDED, "technique", "K1")])
    r = _runner(sid, rid, llm)
    r.run_name = "PHP login test with sqlmap"
    await r._learn_from_run()
    prompt = llm.seen[0][0][-1]["content"]
    known = prompt.split("Already known, reference data")[1]
    assert f"[REDCELL:UNTRUSTED {r._nonce}]" in known and "- K1 [technique] " + SQLI in known
    [entry] = await _entries()
    assert (entry.id, entry.content, entry.confidence) == (kid, SQLI, pytest.approx(0.7))
    assert entry.source_sessions == ["ses-earlier", sid]
    assert r.events[-1][2] == "knowledge base: 0 new from this run, 1 confirmed again"


@pytest.mark.parametrize("known, category", [("K9", "technique"), ("ke-anything", "technique"), (7, "technique"),
                                             ("K1", "pitfall")])
async def test_an_id_that_was_not_shown_or_the_opposite_outcome_confirms_nothing(session, known, category):
    sid, rid = session
    await _add(SQLI, tags=["php"], confidence=0.6)
    r = _runner(sid, rid, ScriptLLM([_confirming(REWORDED, category, known)]))
    r.run_name = "PHP login test with sqlmap"
    await r._learn_from_run()
    first, second = await _entries()
    assert first.confidence == 0.6 and first.source_sessions == []
    assert second.content == REWORDED


async def test_a_lesson_that_neither_confirms_nor_repeats_is_stored(session, vectors):
    sid, rid = session
    vectors["Login forms"] = _vector(1.0)
    vectors["Kerberoasting"] = _vector(0.0, 1.0)
    await _add(SQLI, tags=["php"], embedding=_vector(1.0))
    fresh = "Kerberoasting needs one valid domain account and works from any joined machine."
    await _runner(sid, rid, ScriptLLM([_lessons((fresh, "technique", []))]))._learn_from_run()
    assert [e.content for e in await _entries()] == [SQLI, fresh]


async def test_a_confirmation_counts_even_when_its_wording_is_refused(session):
    sid, rid = session
    kid = await _add(SQLI, tags=["php"], confidence=0.6)
    r = _runner(sid, rid, ScriptLLM([_confirming("The login on 10.0.0.5 was injectable with sqlmap.", "technique", "k1")]))
    r.run_name = "PHP login test with sqlmap"
    await r._learn_from_run()
    [entry] = await _entries()
    assert entry.id == kid and entry.confidence == pytest.approx(0.7) and "10.0.0.5" not in entry.content


async def test_nothing_learned_stores_nothing(session):
    sid, rid = session
    r = _runner(sid, rid, ScriptLLM([_lessons()]))
    await r._learn_from_run()
    assert await _entries() == [] and r.events == []


class _Broken:
    async def complete(self, messages, tools=None, tool_choice="auto"):
        raise RuntimeError("provider is down")


@pytest.mark.parametrize("llm", [_Broken(), ScriptLLM([{"content": "I learned a lot."}])])
async def test_a_failed_or_unreadable_answer_logs_a_warning(session, llm, monkeypatch):
    sid, rid = session
    warnings = []
    monkeypatch.setattr(learning._log, "warning", lambda msg, *a, **k: warnings.append(msg % a))
    await _runner(sid, rid, llm)._learn_from_run()
    assert await _entries() == []
    assert len(warnings) == 1 and rid in warnings[0]


async def test_the_switch_turns_learning_off(session):
    sid, rid = session
    llm = ScriptLLM([_lessons((SQLI, "technique", []))])
    await _set_learning(False)
    try:
        await _runner(sid, rid, llm)._learn_from_run()
    finally:
        await _set_learning(True)
    assert llm.seen == [] and await _entries() == []


async def test_a_run_that_used_up_its_tokens_does_not_ask_for_lessons(session):
    sid, rid = session
    llm = ScriptLLM([_lessons((SQLI, "technique", []))])
    r = _runner(sid, rid, llm)
    r._budget_exhausted = True
    await r._learn_from_run()
    assert llm.seen == []


async def test_a_finished_run_learns_and_stays_completed_when_learning_breaks(session, monkeypatch):
    sid, rid = session
    script = [_msg(_call("decide_objective", objective_driven=False)),
              _msg(_call("finish", "c1", summary="Assessment done."))]
    run, _ = await _drive(rid, ScriptLLM([*script, _lessons((SQLI, "technique", []))]))
    assert run.status == "completed"
    assert [e.content for e in await _entries()] == [SQLI]

    async def broken(self):
        raise RuntimeError("boom")

    monkeypatch.setattr(LiveRunner, "_extract_lessons", broken)
    async with session_scope() as s:
        await runs_repo.set_status(s, rid, "running")
    run, _ = await _drive(rid, ScriptLLM(script[1:]))
    assert run.status == "completed"


async def test_retrieval_without_embeddings_matches_words_and_tags(session):
    php = await _add(SQLI, tags=["php", "sql-injection"])
    tagged = await _add("Lockout plugins answer every try the same way.", tags=["wordpress"])
    await _add("Kerberoasting needs one valid domain account.", tags=["active-directory"])
    async with session_scope() as s:
        by_words = await memory_repo.relevant_knowledge(s, "Check the PHP login form for injection", None)
        by_tag = await memory_repo.relevant_knowledge(s, "Enumerate the WordPress plugins folder", None)
        nothing = await memory_repo.relevant_knowledge(s, "test the web application", None)
    assert [e.id for e in by_words] == [php]
    assert by_tag[0].id == tagged
    assert nothing == []


async def test_retrieval_prefers_operator_entries_and_leaves_out_unrelated_ones():
    learned = await _add("learned", source="run", confidence=0.6, embedding=_vector(1.0))
    written = await _add("written", confidence=1.0, embedding=_vector(0.95, 0.312))
    await _add("unrelated", embedding=_vector(0.0, 0.0, 1.0))
    loose = await _add("sqlmap and mysql notes saved without an embedding")
    async with session_scope() as s:
        rows = await memory_repo.relevant_knowledge(s, "sqlmap against mysql", _vector(1.0), 3)
    assert [r.id for r in rows] == [written, learned, loose]


async def test_an_executor_gets_matching_notes_and_the_operator_sees_which(session):
    sid, rid = session
    kid = await _add(SQLI, tags=["php"], source="run", category="technique")
    await _add("Kerberoasting needs one valid domain account.")
    r = _runner(sid, rid, ScriptLLM([]))
    r._tool_catalog = ""
    messages = await r._executor_preamble("web", "Test the PHP login form for SQL injection", [])
    [notes] = [m for m in messages if m["content"].startswith(learning.KNOWLEDGE_HEADER)]
    assert notes["role"] == "user" and SQLI in notes["content"] and "Kerberoasting" not in notes["content"]
    [(source, typ, text)] = r.events
    assert (source, typ) == ("web", "knowledge")
    assert json.loads(text) == {
        "stage": "executor", "objective": "Test the PHP login form for SQL injection",
        "entries": [{"id": kid, "text": SQLI, "category": "technique", "source": "run"}]}


async def test_the_plan_lookup_uses_the_objective_and_is_kept_with_the_run(session):
    sid, rid = session
    async with session_scope() as s:
        await runs_repo.merge_planner(s, rid, {"objective": {
            "mode": "objective", "text": "Read the database through the PHP login form", "met": False}})
    kid = await _add(SQLI)
    llm = ScriptLLM([_msg(_call("finish", "c1", summary="Stopped here."))])
    await _drive(rid, llm)
    assert any(SQLI in str(m["content"]) for m in llm.seen[0][0])
    async with session_scope() as s:
        rows = await events_repo.list_for_session(s, sid, type="knowledge")
    assert [(e.run_id, e.source) for e in rows] == [(rid, "orchestrator")]
    use = json.loads(rows[0].text)
    assert use["stage"] == "plan" and [e["id"] for e in use["entries"]] == [kid]


async def test_no_match_means_no_event(session):
    sid, rid = session
    await _add("Kerberoasting needs one valid domain account.")
    r = _runner(sid, rid, ScriptLLM([]))
    assert await r._executor_knowledge("web", "Test the PHP login form") == ""
    assert r.events == []


def test_the_notes_stay_inside_the_budget():
    rows = [KnowledgeEntry(id=f"k{i}", content="word " * 400, category="technique", source=None) for i in range(9)]
    notes, used = learning.render_knowledge(rows)
    assert 0 < len(used) < 9
    assert len(notes) <= learning.KNOWLEDGE_BUDGET + len(learning.KNOWLEDGE_HEADER) + len(used)


async def test_embedding_stops_after_repeated_failures(monkeypatch):
    calls = []

    async def embed_text(text, target=None):
        calls.append(text)

    monkeypatch.setattr(embeddings, "embed_text", embed_text)
    r = LiveRunner(object(), "run-embed")
    assert [await r._embed("x") for _ in range(4)] == [None] * 4
    assert len(calls) == learning.MAX_EMBED_FAILURES
