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


def parse_vtt(text: str) -> list[Cue]:
    """Parse WebVTT text. NOTE/STYLE/REGION blocks are skipped."""
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if not text.startswith("WEBVTT"):
        raise ValueError("missing WEBVTT header")
    cues: list[Cue] = []
    for block in re.split(r"\n\s*\n", text.strip())[1:]:
        lines = block.split("\n")
        if lines[0].startswith(("NOTE", "STYLE", "REGION")):
            continue
        ident = None
        if "-->" not in lines[0]:
            ident, lines = lines[0], lines[1:]
        if not lines or "-->" not in lines[0]:
            continue
        start_raw, rest = _ARROW.split(lines[0].strip(), maxsplit=1)
        parts = rest.split()
        cue = Cue(
            parse_timestamp(start_raw),
            parse_timestamp(parts[0]),
            "\n".join(lines[1:]).strip(),
            len(cues) + 1,
        )
        if ident:
            cue.meta["id"] = ident
        if len(parts) > 1:
            cue.meta["settings"] = " ".join(parts[1:])
        cues.append(cue)
    return cues
