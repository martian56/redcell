"""Long playbooks: the opening part, the list of sections and reading one section."""

from __future__ import annotations

import json
import time

from redcell_core.engine.run import executor as executor_mod
from redcell_core.engine.tools import EXECUTOR_TOOLS
from redcell_core.skills import load_skills, read_section, render_skills, shortened_skills
from redcell_core.skills.loader import Skill
from redcell_core.skills.sections import SECTION_CHARS, sections

BODY = "\n".join([
    "Opening words.", "", "# Recon", "Map it.", "## Hosts", "h " * 4500, "## Ports", "Port notes.",
    "```sh", "# not a heading", "```", "~~~~", "~~~", "# still code", "~~~~", "# 1. Exploit C# ##", "Exploit notes.",
    "## Ports", "Second ports.", "#nospace", "# Cleanup", "Remove it.",
])


def _skill(name: str = "Long one", body: str = BODY) -> Skill:
    return Skill(name=name, description="About it.", body=body)


def _text(section: str, **kw) -> str:
    return read_section([_skill()], "Long one", section, **kw)["text"]


def test_sections_follow_heading_levels_and_skip_code():
    found = sections(BODY)
    assert [(s.number, s.level, s.title) for s in found] == [
        (1, 1, "Recon"), (2, 2, "Hosts"), (3, 2, "Ports"), (4, 1, "1. Exploit C#"), (5, 2, "Ports"), (6, 1, "Cleanup")]
    assert BODY[found[0].start:found[0].end].rstrip().endswith("~~~~")
    assert sections("no headings\n#\n") == []


def test_a_short_playbook_is_shown_as_before():
    for skill in load_skills():
        assert shortened_skills([skill]) == []
        assert render_skills([skill]).endswith(f"\n\n## {skill.name}\n{skill.description}\n\n{skill.body}")


def test_a_long_playbook_shows_its_opening_and_sections_within_the_same_budget():
    short = Skill(name="Short", description="d", body="closing step")
    text = render_skills([_skill(), short])
    assert len(text) <= 8000 and text.endswith("closing step")
    assert "Opening words." in text and "read_playbook" in text
    for line in ("[1] Recon", "[4] 1. Exploit C#", "[6] Cleanup"):
        assert line in text
    assert [s.name for s in shortened_skills([_skill(), short])] == ["Long one"]


def test_the_place_where_the_text_stops_can_be_used_to_read_on():
    body = "".join(f"{n:05d} " for n in range(4000))
    text = render_skills([_skill(body=body)])
    shown = int(text.split("stops here at character ")[1].split(" ")[0])
    assert text.split("\n\n[This playbook")[0].endswith(body[:shown].rstrip())
    assert read_section([_skill(body=body)], "Long one", None, shown)["text"].startswith(body[shown:shown + 50])


def test_a_long_list_of_sections_keeps_the_top_levels_and_the_budget():
    body = "\n".join(f"# Part {n}\n" + "\n".join(f"## Detail {n}.{k}\ntext" for k in range(40)) for n in range(30))
    text = render_skills([_skill(body=body)])
    assert len(text) <= 8000
    listing = text.split("Sections:\n")[1]
    assert "Part 29" in listing and "Detail" not in listing
    many = render_skills([_skill(body="\n".join(f"# Part {n}\ntext" for n in range(5000)))])
    assert len(many) <= 8000


def test_a_section_is_found_by_heading_number_or_part_of_it():
    assert _text("Cleanup") == _text("6") == _text("[6] Cleanup") == _text("## cleanup") == "# Cleanup\nRemove it."
    assert _text("1. Exploit C#") == _text("exploit") == _text("[4] 1. Exploit C#")
    assert "Second ports." in _text("exploit") and "Second ports." not in _text("Ports")
    assert "Second ports." in _text("5")


def test_a_long_section_comes_in_bounded_parts():
    first = read_section([_skill()], "long one", "Hosts")
    assert len(first["text"]) == SECTION_CHARS and first["next_offset"] == SECTION_CHARS
    rest = read_section([_skill()], "long-one", "Hosts", first["next_offset"])
    assert rest["text"] and "next_offset" not in rest
    assert first["text"] + rest["text"] == _text_of("Hosts")


def _text_of(title: str) -> str:
    section = next(s for s in sections(BODY) if s.title == title)
    return BODY[section.start:section.end].rstrip()


def test_only_attached_playbooks_can_be_read():
    out = read_section([_skill()], "SQL injection testing")
    assert out == {"error": "that playbook is not attached to you", "attached": ["Long one"]}
    assert "error" in read_section([], "Long one") and "error" in read_section([_skill()], None)
    missing = read_section([_skill()], "Long one", "../../etc/passwd")
    assert "no such section" in missing["error"] and "Recon" in missing["sections"]


def test_odd_arguments_are_harmless():
    whole = read_section([_skill()], "Long one", "  ")
    assert whole["text"].startswith("Opening words.") and "[2] Hosts" in whole["sections"]
    for offset in (-5, "x", [], float("inf"), None):
        assert read_section([_skill()], "Long one", None, offset)["text"].startswith("Opening")
    assert read_section([_skill()], "Long one", "Cleanup", 10**9)["text"] == ""
    assert "text" in read_section([_skill()], "Long one", 6)


def test_awkward_text_is_split_quickly():
    started = time.perf_counter()
    for body in ("# " + " " * 1_000_000 + "x", "#" * 1_000_000, "# a\n" * 250_000, "```\n" * 250_000,
                 "\n".join("#" * (n % 6 + 1) + " h" for n in range(200_000))):
        render_skills([_skill(body=body)])
        read_section([_skill(body=body)], "Long one", "zzz")
    assert time.perf_counter() - started < 20


def _runner(monkeypatch, calls: list[dict]):
    from redcell_core.engine.runner import LiveRunner

    r = LiveRunner(object(), "run-sections")
    seen: dict = {"tools": [], "events": []}
    replies = iter(calls)

    async def complete(messages, tools, source=None):
        seen["tools"].append([t["function"]["name"] for t in tools])
        seen["messages"] = messages
        return next(replies)

    async def nothing(*args, **kwargs):
        return None

    async def event(*args, **kwargs):
        seen["events"].append(args)

    async def preamble(*args, **kwargs):
        return []

    for name, stub in {"_complete": complete, "_gate": nothing, "_stopped": nothing, "_event": event,
                       "_executor_preamble": preamble, "_decision_open": nothing, "_decision_close": nothing}.items():
        monkeypatch.setattr(r, name, stub)
    monkeypatch.setattr(r, "_assistant_msg", lambda msg: {"role": "assistant"})
    monkeypatch.setattr(r, "_caught_shells_note", lambda: "")
    return r, seen


def _call(name: str, **args) -> dict:
    return {"content": "", "tool_calls": [{"id": f"c-{name}", "name": name, "arguments": json.dumps(args)}]}


async def test_an_executor_can_read_a_section_of_its_long_playbook(monkeypatch):
    r, seen = _runner(monkeypatch, [_call("read_playbook", playbook="Long one", section="Cleanup"),
                                    _call("read_playbook", playbook="Other"), _call("report", summary="done")])
    out = await r._delegate_steps("recon", "map it", 5, [_skill()], "a", "s", None)
    assert out["summary"] == "done"
    assert all("read_playbook" in names for names in seen["tools"])
    results = [json.loads(m["content"]) for m in seen["messages"] if m.get("name") == "read_playbook"]
    assert results[0]["text"] == "# Cleanup\nRemove it."
    assert "not attached" in results[1]["error"]


async def test_the_tool_is_offered_only_with_a_shortened_playbook(monkeypatch):
    for skills in (None, [], [Skill(name="Short", description="d", body="x")]):
        r, seen = _runner(monkeypatch, [_call("report", summary="done")])
        await r._delegate_steps("recon", "map it", 5, skills, "a", "s", None)
        assert "read_playbook" not in seen["tools"][0]
    assert "read_playbook" not in {t["function"]["name"] for t in EXECUTOR_TOOLS}
    assert executor_mod.READ_PLAYBOOK_TOOL["function"]["name"] == "read_playbook"
