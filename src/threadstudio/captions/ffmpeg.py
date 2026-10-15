"""Build ffmpeg commands that burn captions into a video."""
from __future__ import annotations

from pathlib import Path


def escape_filter_path(path: str | Path) -> str:
    """Escape a path for use inside an ffmpeg filtergraph (handles ``C:\\`` on Windows)."""
    value = Path(path).as_posix()
    return value.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def build_burn_command(
    video: str | Path,
    subtitles: str | Path,
    output: str | Path,
    *,
    ffmpeg: str = "ffmpeg",
    crf: int = 20,
    preset: str = "medium",
    encoder: str | None = None,
    force_style: str | None = None,
    fonts_dir: str | Path | None = None,
) -> list[str]:
    """Return an argv list; pass ``encoder='h264_nvenc'`` to use the GPU."""
    sub = escape_filter_path(subtitles)
    if str(subtitles).lower().endswith((".ass", ".ssa")):
        flt = f"ass='{sub}'"
    else:
        flt = f"subtitles='{sub}'"
        if force_style:
            flt += f":force_style='{force_style}'"
    if fonts_dir:
        flt += f":fontsdir='{escape_filter_path(fonts_dir)}'"
    cmd = [ffmpeg, "-y", "-i", str(video), "-vf", flt]
    if encoder:
        cmd += ["-c:v", encoder, "-cq", str(crf)]
    else:
        cmd += ["-c:v", "libx264", "-crf", str(crf), "-preset", preset]
    cmd += ["-c:a", "copy", str(output)]
    return cmd
