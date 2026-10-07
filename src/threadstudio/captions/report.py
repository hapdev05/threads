"""Plain text and machine-readable caption summaries."""
from __future__ import annotations

from dataclasses import asdict

from .analytics import CaptionStats


def to_text(stats: CaptionStats) -> str:
    """Render one labeled metric per line, including the unit where applicable."""
    lines = []
    for name, value in asdict(stats).items():
        label = name.replace("_", " ").capitalize()
        lines.append(f"{label}: {value if value is not None else 'n/a'}")
    return "\n".join(lines) + "\n"
