import pytest
from redcell_core.engine.run import objective as obj
from redcell_core.engine.runner import LiveRunner

BUGS = ("1. SQL injection (CRITICAL, CWE-89). /src/login.php:14 joins the username into the query.\n"
        "2. Command injection (CRITICAL, CWE-78). /src/ping.php:9 passes the address to a shell.\n"
        "3. Unrestricted file upload (HIGH, CWE-434). /src/upload.php:9 uses move_uploaded_file unchecked.")


async def _declare(monkeypatch, result):
    r = LiveRunner(object(), "run-obj-result")
    r._objective = obj.ObjectiveState(mode=obj.OBJECTIVE, text="Report the three worst bugs.", source="model")
    posted = []

    async def message(text):
        posted.append(text)

    async def nothing(*a, **k):
        return None

    monkeypatch.setattr(r, "_message_operator", message)
    for name in ("_event", "_save_objective", "_wind_down_executors", "_close_open_tasks"):
        monkeypatch.setattr(r, name, nothing)
    out = await r._declare_objective_met({"result": result, "steps": ["Read the source"]})
    assert out["ok"]
    return posted[0]


@pytest.mark.asyncio
async def test_a_long_result_reaches_the_chat_whole_with_its_line_breaks(monkeypatch):
    result = BUGS + "\n\n" + "The upload path is reachable without a login. " * 40 + "End of answer."
    text = await _declare(monkeypatch, result)
    assert text.startswith(f"Result:\n\n{result}\n\nObjective met: ")


@pytest.mark.asyncio
async def test_a_result_over_the_cap_ends_on_a_sentence_and_says_so(monkeypatch):
    sentence = "The upload handler on low.php:9 trusts the file name. "
    result = sentence * 1000
    text = await _declare(monkeypatch, result)
    kept, marker = text.split("Objective met:")[0].removeprefix("Result:").strip().split("\n\n")
    assert kept.endswith("trusts the file name.")
    assert len(kept) <= obj.RESULT_MAX
    assert marker == f"[Result shortened: {len(result.strip()) - len(kept)} more characters not shown]"


def test_a_result_without_sentences_is_cut_between_words():
    kept = obj.clean_result("word " * 5000).split("\n\n")[0]
    assert set(kept.split()) == {"word"}


@pytest.mark.parametrize("gap", [" ", "  ", " \t "])
def test_a_numbered_item_is_not_mistaken_for_a_sentence_end(gap):
    first = "a" * (obj.RESULT_MAX - 40) + " is broken."
    kept = obj.clean_result(first + gap + "3. " + "b" * 200).split("\n\n")[0]
    assert kept == first


@pytest.mark.parametrize("indent", ["", "   "])
def test_a_numbered_line_is_not_mistaken_for_a_sentence_end(indent):
    first = "a" * (obj.RESULT_MAX - 40) + " is broken."
    kept = obj.clean_result(f"{first}\n{indent}12. " + "b" * 200).split("\n\n")[0]
    assert kept == first


def test_a_sentence_can_end_with_a_number():
    kept = obj.clean_result("The port is 443. " * 1000).split("\n\n")[0]
    assert kept.endswith("The port is 443.")
    assert obj.RESULT_MAX - len(kept) < len("The port is 443. ")


def test_blank_results_stay_empty():
    assert obj.clean_result(None) == "" and obj.clean_result(" \n ") == ""
