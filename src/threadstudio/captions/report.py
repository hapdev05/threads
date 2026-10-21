"""Plain text and machine-readable caption summaries."""
from __future__ import annotations

import csv
import io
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


def to_csv(stats: CaptionStats) -> str:
    """Write one row with a header. Unavailable values are empty cells."""
    output = io.StringIO(newline="")
    row = asdict(stats)
    writer = csv.DictWriter(output, fieldnames=list(row), lineterminator="\n")
    writer.writeheader()
    writer.writerow(row)
    return output.getvalue()
