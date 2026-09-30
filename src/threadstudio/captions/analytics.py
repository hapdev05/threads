"""Summary metrics for subtitle tracks. All times are in milliseconds."""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Iterable

from .cue import Cue
from .validate import Rules, chars_per_second, validate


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
    gap_count: int
    total_gap_ms: int
    longest_gap_ms: int
    flagged_count: int
    quality_percent: float | None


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

    # Keep the furthest end so nested cues cannot create phantom gaps.
    gaps = []
    end = None
    for cue in sorted(track, key=lambda item: item.start):
        if cue.duration == 0:
            continue
        if end is not None and cue.start > end:
            gaps.append(cue.start - end)
        end = cue.end if end is None else max(end, cue.end)

    # One cue may trigger several rules. Count it once for the pass rate.
    flagged = {issue.index for issue in validate(track, rules)}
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
        gap_count=len(gaps),
        total_gap_ms=sum(gaps),
        longest_gap_ms=max(gaps, default=0),
        flagged_count=len(flagged),
        quality_percent=round(100 * (count - len(flagged)) / count, 2) if count else None,
    )
