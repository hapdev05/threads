"""Summary metrics for subtitle tracks. All times are in milliseconds."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .cue import Cue


@dataclass(frozen=True)
class CaptionStats:
    cue_count: int
    empty_count: int


def analyze(cues: Iterable[Cue]) -> CaptionStats:
    """Summarize a track without changing its order or editing the cues."""
    track = list(cues)
    count = len(track)
    return CaptionStats(
        cue_count=count,
        empty_count=sum(not cue.text.strip() for cue in track),
    )
