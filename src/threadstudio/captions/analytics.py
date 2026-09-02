"""Summary metrics for subtitle tracks. All times are in milliseconds."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .cue import Cue


@dataclass(frozen=True)
class CaptionStats:
    cue_count: int
    empty_count: int
    total_duration_ms: int
    mean_duration_ms: float | None
    word_count: int
    character_count: int


def analyze(cues: Iterable[Cue]) -> CaptionStats:
    """Summarize a track without changing its order or editing the cues."""
    track = list(cues)
    count = len(track)
    total = sum(cue.duration for cue in track)
    return CaptionStats(
        cue_count=count,
        empty_count=sum(not cue.text.strip() for cue in track),
        total_duration_ms=total,
        mean_duration_ms=round(total / count, 2) if count else None,
        word_count=sum(len(cue.text.split()) for cue in track),
        character_count=sum(len(cue.text.replace("\n", "")) for cue in track),
    )
