"""SubRip (.srt) reader and writer."""
from __future__ import annotations

import re
from typing import Iterable

from .cue import Cue
from .timecode import format_timestamp, parse_timestamp

_ARROW = re.compile(r"\s*-->\s*")
_BLOCK_SPLIT = re.compile(r"\n\s*\n")


def _normalise_newlines(text: str) -> str:
    return text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")


def parse_srt(text: str) -> list[Cue]:
    """Parse SRT text into cues. Missing/garbled index lines are tolerated."""
    cues: list[Cue] = []
    for block in _BLOCK_SPLIT.split(_normalise_newlines(text).strip()):
        lines = block.split("\n")
        if not lines or not lines[0].strip():
            continue
        index_line = ""
        if "-->" not in lines[0]:
            index_line, lines = lines[0], lines[1:]
        if not lines or "-->" not in lines[0]:
            raise ValueError(f"malformed SRT block: {block[:40]!r}")
        start_raw, end_raw = _ARROW.split(lines[0].strip(), maxsplit=1)
        end_raw = end_raw.split()[0]  # drop legacy X1:/Y1: position hints
        index = int(index_line) if index_line.strip().isdigit() else len(cues) + 1
        text_body = "\n".join(lines[1:]).strip()
        cues.append(Cue(parse_timestamp(start_raw), parse_timestamp(end_raw), text_body, index))
    return cues


def write_srt(cues: Iterable[Cue]) -> str:
    """Serialise cues to SRT, renumbering from 1."""
    blocks = [
        f"{i}\n{format_timestamp(cue.start)} --> {format_timestamp(cue.end)}\n{cue.text}"
        for i, cue in enumerate(cues, start=1)
    ]
    return "\n\n".join(blocks) + ("\n" if blocks else "")
