"""Subtitle quality checks (reading speed, duration, layout, overlaps)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .cue import Cue
from .text import display_width


@dataclass(frozen=True)
class Issue:
    index: int
    code: str
    message: str


@dataclass
class Rules:
    max_cps: float = 17.0
    min_duration_ms: int = 700
    max_duration_ms: int = 7000
    max_line_width: int = 42
    max_lines: int = 2


def chars_per_second(cue: Cue) -> float:
    chars = len(cue.text.replace("\n", ""))
    if cue.duration <= 0:
        return float("inf") if chars else 0.0
    return chars / (cue.duration / 1000)


def validate(cues: Iterable[Cue], rules: Rules | None = None) -> list[Issue]:
    rules = rules or Rules()
    issues: list[Issue] = []
    prev_end: int | None = None
    for i, cue in enumerate(cues, start=1):
        if not cue.text.strip():
            issues.append(Issue(i, "empty", "cue has no text"))
        if cue.duration < rules.min_duration_ms:
            issues.append(Issue(i, "too_short", f"{cue.duration} ms < {rules.min_duration_ms} ms"))
        if cue.duration > rules.max_duration_ms:
            issues.append(Issue(i, "too_long", f"{cue.duration} ms > {rules.max_duration_ms} ms"))
        cps = chars_per_second(cue)
        if cps > rules.max_cps:
            issues.append(Issue(i, "fast", f"{cps:.1f} chars/s > {rules.max_cps}"))
        lines = cue.text.split("\n")
        if len(lines) > rules.max_lines:
            issues.append(Issue(i, "too_many_lines", f"{len(lines)} lines > {rules.max_lines}"))
        widest = max((display_width(line) for line in lines), default=0)
        if widest > rules.max_line_width:
            issues.append(Issue(i, "wide", f"line width {widest} > {rules.max_line_width}"))
        if prev_end is not None and cue.start < prev_end:
            issues.append(Issue(i, "overlap", f"starts {prev_end - cue.start} ms before previous ends"))
        prev_end = cue.end
    return issues
