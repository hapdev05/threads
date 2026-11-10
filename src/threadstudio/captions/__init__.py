"""Caption toolkit: parse, transform, validate and export subtitles."""
from __future__ import annotations

from .align import Segment, cues_from_segments, segments_from_manifest
from .ass import AssStyle, write_ass
from .batch import convert_dir
from .cue import Cue
from .formats import detect_format, dumps, load, loads, save
from .presets import PRESETS, canvas_for, get_preset
from .timecode import format_timestamp, parse_timestamp
from .timing import fix_overlaps, merge_short, scale, shift, split_long
from .validate import Rules, validate

__version__ = "0.4.0"

__all__ = [
    "PRESETS",
    "AssStyle",
    "Cue",
    "Rules",
    "Segment",
    "canvas_for",
    "convert_dir",
    "cues_from_segments",
    "detect_format",
    "dumps",
    "fix_overlaps",
    "format_timestamp",
    "get_preset",
    "load",
    "loads",
    "merge_short",
    "parse_timestamp",
    "save",
    "scale",
    "segments_from_manifest",
    "shift",
    "split_long",
    "validate",
    "write_ass",
]
