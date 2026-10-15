"""Batch conversion for whole folders of subtitles."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .cue import Cue
from .formats import EXTENSIONS, load, save

Transform = Callable[[list[Cue]], list[Cue]]


@dataclass
class BatchResult:
    source: Path
    target: Path | None
    cues: int = 0
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def find_subtitles(root: str | Path, recursive: bool = True) -> list[Path]:
    readable = {ext for ext, fmt in EXTENSIONS.items() if fmt != "ass"}
    pattern = "**/*" if recursive else "*"
    return sorted(p for p in Path(root).glob(pattern) if p.is_file() and p.suffix.lower() in readable)


def convert_dir(
    src: str | Path,
    dst: str | Path,
    fmt: str,
    *,
    transform: Transform | None = None,
    workers: int = 4,
) -> list[BatchResult]:
    """Convert every subtitle under ``src`` to ``fmt``, mirroring folders into ``dst``."""
    src, dst = Path(src), Path(dst)

    def one(path: Path) -> BatchResult:
        target = (dst / path.relative_to(src)).with_suffix(f".{fmt}")
        try:
            cues = load(path)
            if transform:
                cues = transform(cues)
            save(cues, target, fmt)
            return BatchResult(path, target, len(cues))
        except (OSError, ValueError, KeyError) as exc:
            return BatchResult(path, None, error=f"{type(exc).__name__}: {exc}")

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return list(pool.map(one, find_subtitles(src)))
