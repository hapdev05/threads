"""Build caption cues from TTS segments (text + measured audio duration)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .cue import Cue
from .text import normalize_text
from .timing import split_long


@dataclass(frozen=True)
class Segment:
    text: str
    duration_ms: int
    speaker: str | None = None
    pause_after_ms: int | None = None


def cues_from_segments(
    segments: Iterable[Segment],
    *,
    start_ms: int = 0,
    default_pause_ms: int = 250,
    max_chars: int = 84,
) -> list[Cue]:
    """Lay segments end to end; empty texts still consume their audio time."""
    cues: list[Cue] = []
    cursor = start_ms
    for seg in segments:
        if seg.duration_ms < 0:
            raise ValueError(f"negative duration for segment {seg.text!r}")
        end = cursor + seg.duration_ms
        text = normalize_text(seg.text)
        if text:
            meta = {"speaker": seg.speaker} if seg.speaker else {}
            cues.append(Cue(cursor, end, text, len(cues) + 1, meta))
        pause = default_pause_ms if seg.pause_after_ms is None else seg.pause_after_ms
        cursor = end + pause
    return split_long(cues, max_chars=max_chars)
