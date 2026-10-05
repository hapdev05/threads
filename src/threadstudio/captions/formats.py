"""Format detection plus load/save helpers for every supported format."""
from __future__ import annotations

from pathlib import Path
from typing import Iterable

from .ass import write_ass
from .cue import Cue
from .jsonio import cues_from_json, cues_to_json
from .srt import parse_srt, write_srt
from .vtt import parse_vtt, write_vtt

READERS = {"srt": parse_srt, "vtt": parse_vtt, "json": cues_from_json}
WRITERS = {"srt": write_srt, "vtt": write_vtt, "json": cues_to_json, "ass": write_ass}
EXTENSIONS = {".srt": "srt", ".vtt": "vtt", ".json": "json", ".ass": "ass", ".ssa": "ass"}


def detect_format(text: str = "", filename: str | Path | None = None) -> str:
    if filename is not None:
        fmt = EXTENSIONS.get(Path(filename).suffix.lower())
        if fmt:
            return fmt
    head = text.lstrip("\ufeff").lstrip()
    if head.startswith("WEBVTT"):
        return "vtt"
    if "[Script Info]" in head[:200]:
        return "ass"
    if head.startswith(("{", "[")):
        return "json"
    return "srt"


def loads(text: str, fmt: str | None = None) -> list[Cue]:
    fmt = fmt or detect_format(text)
    reader = READERS.get(fmt)
    if reader is None:
        raise ValueError(f"reading {fmt!r} is not supported")
    return reader(text)


def dumps(cues: Iterable[Cue], fmt: str, **options) -> str:
    writer = WRITERS.get(fmt)
    if writer is None:
        raise ValueError(f"unknown output format {fmt!r}")
    return writer(list(cues), **options)


def load(path: str | Path, fmt: str | None = None) -> list[Cue]:
    path = Path(path)
    text = path.read_text(encoding="utf-8-sig")
    return loads(text, fmt or detect_format(text, path))


def save(cues: Iterable[Cue], path: str | Path, fmt: str | None = None, **options) -> Path:
    path = Path(path)
    fmt = fmt or detect_format(filename=path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dumps(cues, fmt, **options), encoding="utf-8")
    return path
