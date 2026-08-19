"""Core caption data model."""
from __future__ import annotations

from dataclasses import dataclass, field, replace


@dataclass
class Cue:
    """A single caption cue. Times are stored in integer milliseconds."""

    start: int
    end: int
    text: str
    index: int = 0
    meta: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.start < 0:
            raise ValueError(f"cue start must be >= 0, got {self.start}")
        if self.end < self.start:
            raise ValueError(f"cue end ({self.end}) is before start ({self.start})")

    @property
    def duration(self) -> int:
        return self.end - self.start

    def copy(self, **changes) -> "Cue":
        """Return a copy with ``changes`` applied; ``meta`` is never shared."""
        changes.setdefault("meta", dict(self.meta))
        return replace(self, **changes)

    def shifted(self, offset_ms: int) -> "Cue":
        return self.copy(start=max(0, self.start + offset_ms), end=max(0, self.end + offset_ms))
