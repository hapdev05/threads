"""Summary metrics for subtitle tracks. All times are in milliseconds."""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Iterable

from .cue import Cue
from .validate import Rules, chars_per_second


@dataclass(frozen=True)
class CaptionStats:
    cue_count: int
    empty_count: int
    total_duration_ms: int
    mean_duration_ms: float | None
    word_count: int
    character_count: int
    mean_cps: float | None
    fast_count: int
    duplicate_count: int


def analyze(cues: Iterable[Cue], rules: Rules | None = None) -> CaptionStats:
    """Summarize a track without changing its order or editing the cues."""
    track = list(cues)
    count = len(track)
    total = sum(cue.duration for cue in track)
    rules = rules or Rules()
    speeds = [chars_per_second(cue) for cue in track]
    # Zero-duration text can be infinitely fast. Exclude it from the mean.
    finite = [speed for speed, cue in zip(speeds, track) if cue.duration > 0]

    normalized = (unicodedata.normalize("NFC", " ".join(cue.text.split()).casefold()) for cue in track)
    nonempty = [text for text in normalized if text]
    return CaptionStats(
        cue_count=count,
        empty_count=sum(not cue.text.strip() for cue in track),
        total_duration_ms=total,
        mean_duration_ms=round(total / count, 2) if count else None,
        word_count=sum(len(cue.text.split()) for cue in track),
        character_count=sum(len(cue.text.replace("\n", "")) for cue in track),
        mean_cps=round(sum(finite) / len(finite), 2) if finite else None,
        fast_count=sum(speed > rules.max_cps for speed in speeds),
        duplicate_count=len(nonempty) - len(set(nonempty)),
    )
