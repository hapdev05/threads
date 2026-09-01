"""Timing transforms: shift, scale, clamp and reindex."""
from __future__ import annotations

from typing import Iterable

from .cue import Cue


def reindex(cues: Iterable[Cue]) -> list[Cue]:
    return [cue.copy(index=i) for i, cue in enumerate(cues, start=1)]


def shift(cues: Iterable[Cue], offset_ms: int) -> list[Cue]:
    """Move every cue by ``offset_ms`` (negative values clamp at zero)."""
    return [cue.shifted(offset_ms) for cue in cues]


def scale(cues: Iterable[Cue], factor: float) -> list[Cue]:
    """Stretch timings, e.g. ``25 / 23.976`` to fix a frame-rate mismatch."""
    if factor <= 0:
        raise ValueError("factor must be positive")
    return [cue.copy(start=round(cue.start * factor), end=round(cue.end * factor)) for cue in cues]


def clamp(cues: Iterable[Cue], max_ms: int) -> list[Cue]:
    """Drop cues starting after ``max_ms`` and trim the ones crossing it."""
    return [cue.copy(end=min(cue.end, max_ms)) for cue in cues if cue.start < max_ms]
