"""Caption toolkit: parse, transform, validate and export subtitles."""
from __future__ import annotations

from .ass import AssStyle, write_ass
from .batch import convert_dir
from .cue import Cue
from .formats import detect_format, dumps, load, loads, save
from .timecode import format_timestamp, parse_timestamp
from .timing import fix_overlaps, merge_short, scale, shift, split_long
from .validate import Rules, validate

__version__ = "0.3.0"

__all__ = [
    "AssStyle",
    "Cue",
    "Rules",
    "convert_dir",
    "detect_format",
    "dumps",
    "fix_overlaps",
    "format_timestamp",
    "load",
    "loads",
    "merge_short",
    "parse_timestamp",
    "save",
    "scale",
    "shift",
    "split_long",
    "validate",
    "write_ass",
]
