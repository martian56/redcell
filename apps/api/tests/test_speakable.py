import pytest
from app.routers.chat_media import _speakable


@pytest.mark.parametrize(("text", "spoken"), [
    ("The user_id field in **api_key** is _empty_.", "The user_id field in api_key is empty."),
    ("__Two words__ and `max__retries`", "Two words and max__retries"),
    ("_See user_id_, then *_both_*", "See user_id, then both"),
    ("See [docs](http://a)", "See docs"),
    ("Before\n```py\nuser_id = 1\n```\nafter", "Before after"),
])
def test_markdown_is_removed_and_names_are_kept(text, spoken):
    assert _speakable(text) == spoken
