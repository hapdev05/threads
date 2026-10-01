"""Word-level timing for karaoke-style captions."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .cue import Cue


@dataclass(frozen=True)
class Word:
    text: str
    start: int
    end: int


def distribute_words(cue: Cue, weights: Sequence[float] | None = None) -> list[Word]:
    """Spread a cue's duration over its words.

    Without explicit ``weights`` each word gets time proportional to its length
    plus one (a rough stand-in for syllable count that works well for TTS).
    """
    words = cue.text.split()
    if not words:
        return []
    if weights is None:
        weights = [len(w) + 1 for w in words]
    if len(weights) != len(words) or any(w < 0 for w in weights):
        raise ValueError("weights must be non-negative and match the word count")
    total = sum(weights) or len(words)
    out: list[Word] = []
    cursor = cue.start
    acc = 0.0
    for i, (word, weight) in enumerate(zip(words, weights)):
        acc += weight if sum(weights) else 1
        end = cue.end if i == len(words) - 1 else cue.start + round(cue.duration * acc / total)
        out.append(Word(word, cursor, end))
        cursor = end
    return out


def from_tts_durations(cue: Cue, durations_ms: Sequence[int]) -> list[Word]:
    """Use per-word durations reported by a TTS engine, rescaled to fit the cue."""
    return distribute_words(cue, [float(d) for d in durations_ms])


def to_ass_karaoke(words: Sequence[Word]) -> str:
    r"""Encode words as ``{\kNN}word`` tags (NN in centiseconds)."""
    return " ".join(f"{{\\k{max(1, round((w.end - w.start) / 10))}}}{w.text}" for w in words)


def words_for(cue: Cue) -> list[Word]:
    """Word timings from ``meta['words']`` (list of [text, start, end]) or estimated."""
    raw = cue.meta.get("words")
    if raw:
        return [Word(str(t), int(s), int(e)) for t, s, e in raw]
    return distribute_words(cue)
