import datetime as dt

import pytest
from redcell_core.run_names import NAME_CHARS, default_run_name

DEC_22 = dt.date(2026, 12, 22)


def test_the_first_words_of_the_instruction_name_the_run():
    assert default_run_name("Review the login and password reset code", 2) == "Review the login and password reset..."
    assert default_run_name("Retest the fixes", 3) == "Retest the fixes"
    assert default_run_name("Capture the user flag.", 1) == "Capture the user flag"


def test_nothing_to_quote_gives_a_numbered_dated_name():
    for blank in (None, "", "   ", "\n\t \n", "...", " . ; "):
        assert default_run_name(blank, 2, DEC_22) == "Run 2, Dec 22"
    assert default_run_name(None, 1, dt.date(2026, 1, 5)) == "Run 1, Jan 5"


def test_a_multi_line_instruction_is_one_line():
    assert default_run_name("Test the API\n\n  focus on auth\r\n- no DoS", 1) == "Test the API focus on auth..."


def test_a_long_instruction_stops_at_a_word():
    name = default_run_name("Authentication-bypass-and-session-fixation review of the checkout flow", 1)
    assert name == "Authentication-bypass-and-session-fixation..."
    assert len(name) <= NAME_CHARS + 3


def test_a_word_longer_than_the_limit_is_cut_not_dropped():
    name = default_run_name("https://shop.example.com/api/v2/orders/export?token=" + "a" * 80, 1)
    assert name == "https://shop.example.com/api/v2/orders/export?to..."
    assert len(name) == NAME_CHARS + 3


@pytest.mark.parametrize("text", [
    "ログインとパスワードリセットのコードを確認し、認証の問題を見つけてください。特にセッション管理を重点的に調べる",
    "Проверьте" + "ПроверьтеПроверьтеПроверьте" * 3,
    "テスト" * 40,
])
def test_non_english_text_keeps_whole_characters(text):
    name = default_run_name(text, 1)
    assert name.endswith("...") and len(name) <= NAME_CHARS + 3
    assert text.startswith(name[:-3])
    name.encode("utf-8")


def test_a_cut_never_lands_inside_a_character():
    family = "\U0001F468\u200d\U0001F469\u200d\U0001F467"
    for lead in range(NAME_CHARS - 6, NAME_CHARS + 1):
        kept = default_run_name("x" * lead + family * 4, 1)[:-3]
        assert kept.startswith("x" * lead)
        assert (len(kept) - lead) % len(family) == 0
    thai = "\u0e01\u0e31"
    kept = default_run_name(thai * 60, 1)[:-3]
    assert len(kept) == NAME_CHARS and kept.endswith("\u0e31")
    kept = default_run_name("a" * (NAME_CHARS - 1) + thai + "b" * 10, 1)[:-3]
    assert kept == "a" * (NAME_CHARS - 1)


def test_a_flag_is_not_cut_in_half():
    flag = "\U0001f1e6\U0001f1ff"
    assert default_run_name("a" * 47 + flag, 1) == "a" * 47 + "..."
    assert default_run_name("a" * 46 + flag + "b", 1) == "a" * 46 + flag + "..."
    assert default_run_name("a" * 45 + flag + flag, 1) == "a" * 45 + flag + "..."
