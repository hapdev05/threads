"""Plain text and machine-readable caption summaries."""
from __future__ import annotations

import json
from dataclasses import asdict

from .analytics import CaptionStats


def to_text(stats: CaptionStats) -> str:
    """Render one labeled metric per line, including the unit where applicable."""
    lines = []
    for name, value in asdict(stats).items():
        label = name.replace("_", " ").capitalize()
        lines.append(f"{label}: {value if value is not None else 'n/a'}")
    return "\n".join(lines) + "\n"


def to_json(stats: CaptionStats) -> str:
    return json.dumps(asdict(stats), indent=2, allow_nan=False) + "\n"
