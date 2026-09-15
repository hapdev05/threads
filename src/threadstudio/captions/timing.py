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


def merge_short(
    cues: Iterable[Cue],
    min_duration_ms: int = 700,
    max_gap_ms: int = 200,
    max_chars: int = 84,
) -> list[Cue]:
    """Join flash-length cues with their neighbour when the gap is small."""
    out: list[Cue] = []
    for cue in cues:
        if out:
            prev = out[-1]
            gap = cue.start - prev.end
            combined = f"{prev.text} {cue.text}"
            too_short = prev.duration < min_duration_ms or cue.duration < min_duration_ms
            if too_short and 0 <= gap <= max_gap_ms and len(combined) <= max_chars:
                out[-1] = prev.copy(end=cue.end, text=combined)
                continue
        out.append(cue)
    return reindex(out)


def split_long(cues: Iterable[Cue], max_chars: int = 84) -> list[Cue]:
    """Split cues whose text exceeds ``max_chars``; time is shared by text length."""
    out: list[Cue] = []
    for cue in cues:
        if len(cue.text) <= max_chars:
            out.append(cue)
            continue
        chunks: list[str] = []
        current = ""
        for word in cue.text.split():
            candidate = f"{current} {word}" if current else word
            if len(candidate) > max_chars and current:
                chunks.append(current)
                current = word
            else:
                current = candidate
        if current:
            chunks.append(current)
        total = sum(len(chunk) for chunk in chunks)
        cursor = cue.start
        for i, chunk in enumerate(chunks):
            last = i == len(chunks) - 1
            end = cue.end if last else cursor + round(cue.duration * len(chunk) / total)
            out.append(cue.copy(start=cursor, end=end, text=chunk))
            cursor = end
    return reindex(out)


def fix_overlaps(cues: Iterable[Cue], min_gap_ms: int = 0) -> list[Cue]:
    """Sort cues and trim each one so it ends ``min_gap_ms`` before the next starts."""
    out: list[Cue] = []
    for cue in sorted(cues, key=lambda c: (c.start, c.end)):
        if out and cue.start < out[-1].end + min_gap_ms:
            prev = out[-1]
            out[-1] = prev.copy(end=max(prev.start, cue.start - min_gap_ms))
        out.append(cue)
    return reindex(out)
