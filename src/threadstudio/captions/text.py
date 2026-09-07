"""Text helpers: display width and line wrapping."""
from __future__ import annotations

import re
import unicodedata


def char_width(ch: str) -> int:
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def display_width(text: str) -> int:
    """Terminal-style width: CJK counts double, combining marks count zero."""
    return sum(char_width(ch) for ch in text)


def wrap_text(text: str, max_width: int = 42) -> list[str]:
    """Greedy word wrap by display width. Words longer than a line stay intact."""
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}" if current else word
        if display_width(candidate) <= max_width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def balance_lines(text: str, max_width: int = 42) -> list[str]:
    """Prefer two lines of similar width over a long first line and a stub."""
    words = text.split()
    joined = " ".join(words)
    if display_width(joined) <= max_width:
        return [joined] if words else []
    best: tuple[int, list[str]] | None = None
    for i in range(1, len(words)):
        top, bottom = " ".join(words[:i]), " ".join(words[i:])
        wt, wb = display_width(top), display_width(bottom)
        if wt <= max_width and wb <= max_width:
            score = abs(wt - wb)
            if best is None or score < best[0]:
                best = (score, [top, bottom])
    return best[1] if best else wrap_text(text, max_width)


_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>|\{\\[^}]*\}")
_EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\uFE0F\u200D]"
)


def strip_tags(text: str) -> str:
    """Remove HTML-ish tags (<i>, <font ...>) and ASS override blocks ({\\b1})."""
    return _TAG_RE.sub("", text)


def strip_emoji(text: str) -> str:
    return _EMOJI_RE.sub("", text)


def normalize_text(
    text: str,
    *,
    nfc: bool = True,
    remove_tags: bool = True,
    remove_emoji: bool = False,
) -> str:
    """Clean cue text: NFC (important for Vietnamese diacritics), tags, spacing."""
    if nfc:
        text = unicodedata.normalize("NFC", text)
    if remove_tags:
        text = strip_tags(text)
    if remove_emoji:
        text = strip_emoji(text)
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line)
