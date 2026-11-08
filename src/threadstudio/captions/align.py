"""Build caption cues from TTS segments (text + measured audio duration)."""
from __future__ import annotations

import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .cue import Cue
from .text import normalize_text
from .timing import split_long


@dataclass(frozen=True)
class Segment:
    text: str
    duration_ms: int
    speaker: str | None = None
    pause_after_ms: int | None = None


def cues_from_segments(
    segments: Iterable[Segment],
    *,
    start_ms: int = 0,
    default_pause_ms: int = 250,
    max_chars: int = 84,
) -> list[Cue]:
    """Lay segments end to end; empty texts still consume their audio time."""
    cues: list[Cue] = []
    cursor = start_ms
    for seg in segments:
        if seg.duration_ms < 0:
            raise ValueError(f"negative duration for segment {seg.text!r}")
        end = cursor + seg.duration_ms
        text = normalize_text(seg.text)
        if text:
            meta = {"speaker": seg.speaker} if seg.speaker else {}
            cues.append(Cue(cursor, end, text, len(cues) + 1, meta))
        pause = default_pause_ms if seg.pause_after_ms is None else seg.pause_after_ms
        cursor = end + pause
    return split_long(cues, max_chars=max_chars)


def wav_duration_ms(path: str | Path) -> int:
    with wave.open(str(path), "rb") as wf:
        return round(wf.getnframes() * 1000 / wf.getframerate())


def segments_from_manifest(items: Iterable[dict], base_dir: str | Path | None = None) -> list[Segment]:
    """Read ``[{"text", "duration_ms" | "audio", "speaker"?, "pause_after_ms"?}, ...]``.

    ``audio`` paths are resolved against ``base_dir``; only .wav is measured here,
    other formats must provide ``duration_ms``.
    """
    out: list[Segment] = []
    for item in items:
        if "duration_ms" in item:
            duration = int(item["duration_ms"])
        elif "audio" in item:
            path = Path(item["audio"])
            if base_dir is not None and not path.is_absolute():
                path = Path(base_dir) / path
            if path.suffix.lower() != ".wav":
                raise ValueError(f"{path.name}: give duration_ms for non-.wav audio")
            duration = wav_duration_ms(path)
        else:
            raise ValueError(f"segment {item.get('text')!r} needs duration_ms or audio")
        out.append(Segment(str(item["text"]), duration, item.get("speaker"), item.get("pause_after_ms")))
    return out
