"""WebVTT (.vtt) reader and writer."""
from __future__ import annotations

import re
from typing import Iterable

from .cue import Cue
from .timecode import format_timestamp, parse_timestamp

_ARROW = re.compile(r"\s*-->\s*")


def write_vtt(cues: Iterable[Cue]) -> str:
    """Serialise cues to WebVTT. ``meta['id']`` and ``meta['settings']`` are preserved."""
    out = ["WEBVTT", ""]
    for cue in cues:
        ident = cue.meta.get("id")
        if ident:
            out.append(str(ident))
        line = f"{format_timestamp(cue.start, '.')} --> {format_timestamp(cue.end, '.')}"
        settings = cue.meta.get("settings")
        if settings:
            line += f" {settings}"
        out.extend([line, cue.text, ""])
    return "\n".join(out)
