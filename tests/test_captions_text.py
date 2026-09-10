import unicodedata

from threadstudio.captions.text import (
    balance_lines,
    display_width,
    normalize_text,
    strip_emoji,
    strip_tags,
    wrap_text,
)


def test_display_width():
    assert display_width("abc") == 3
    assert display_width("日本") == 4
    assert display_width(unicodedata.normalize("NFD", "việt")) == 4


def test_wrap_and_balance():
    text = "một hai ba bốn năm sáu bảy tám chín mười"
    assert all(display_width(line) <= 12 for line in wrap_text(text, 12))
    top, bottom = balance_lines("aaaa bbbb cccc dddd eeee", 15)
    assert abs(len(top) - len(bottom)) <= 5
    assert balance_lines("short", 42) == ["short"]
    assert balance_lines("", 42) == []


def test_normalize():
    raw = unicodedata.normalize("NFD", "  <i>Xin   chào</i>  {\\b1}bạn 😀 \n\n ")
    assert normalize_text(raw) == "Xin chào bạn 😀"
    assert normalize_text(raw, remove_emoji=True) == "Xin chào bạn"
    assert strip_tags("<font color=red>x</font>") == "x"
    assert strip_emoji("ok 👍🏽") == "ok "
