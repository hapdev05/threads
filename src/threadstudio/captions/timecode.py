"""Timestamp parsing and formatting helpers."""
from __future__ import annotations

import re

_TS_RE = re.compile(r"^(?:(\d+):)?(\d{1,2}):(\d{1,2})[,.](\d{1,3})$")


def ms_to_parts(ms: int) -> tuple[int, int, int, int]:
    if ms < 0:
        raise ValueError(f"negative time: {ms}")
    hours, rem = divmod(ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1000)
    return hours, minutes, seconds, millis


def format_timestamp(ms: int, sep: str = ",") -> str:
    """Format ``ms`` as ``HH:MM:SS,mmm`` (SRT) or ``HH:MM:SS.mmm`` with ``sep='.'``."""
    h, m, s, f = ms_to_parts(ms)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{f:03d}"


def parse_timestamp(value: str) -> int:
    """Parse SRT/VTT style timestamps (hours optional) into milliseconds."""
    match = _TS_RE.match(value.strip())
    if not match:
        raise ValueError(f"invalid timestamp: {value!r}")
    hours, minutes, seconds, frac = match.groups()
    millis = int(frac.ljust(3, "0"))
    return ((int(hours or 0) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + millis
