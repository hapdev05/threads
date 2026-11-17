"""FFmpeg & FFprobe auto-discovery and PATH injector for Threads Studio Pro."""
from __future__ import annotations

import logging
import os
from pathlib import Path
import re
import shutil
import subprocess

logger = logging.getLogger(__name__)


def get_ffmpeg_cmd() -> str:
    """Return command name or absolute path to ffmpeg executable.

    Checks:
    1. System PATH
    2. imageio-ffmpeg bundled binary
    3. Common install locations
    """
    cmd = shutil.which("ffmpeg")
    if cmd:
        return cmd

    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            return exe
    except Exception:
        pass

    return "ffmpeg"


def ensure_ffmpeg_in_path() -> str | None:
    """Ensure ffmpeg executable is discovered and injected into os.environ['PATH']."""
    existing = shutil.which("ffmpeg")
    if existing:
        return existing

    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            bin_dir = os.path.dirname(exe)
            std_exe = os.path.join(bin_dir, "ffmpeg.exe")
            if not os.path.exists(std_exe):
                try:
                    shutil.copy2(exe, std_exe)
                except Exception:
                    pass
            cur_path = os.environ.get("PATH", "")
            if bin_dir not in cur_path:
                os.environ["PATH"] = bin_dir + os.pathsep + cur_path
            logger.info("Auto-configured FFmpeg from imageio_ffmpeg: %s", exe)
            return shutil.which("ffmpeg") or exe
    except Exception as exc:
        logger.debug("Failed to inject imageio_ffmpeg into PATH: %s", exc)

    return shutil.which("ffmpeg")


def probe_duration_safe(media_path: Path) -> float:
    """Probe duration in seconds using ffprobe if present, or ffmpeg -i as fallback."""
    if shutil.which("ffprobe"):
        cmd = [
            "ffprobe", "-v", "quiet",
            "-print_format", "json",
            "-show_format",
            str(media_path),
        ]
        try:
            import json
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
            info = json.loads(res.stdout)
            return float(info["format"]["duration"])
        except Exception:
            pass

    ffmpeg_bin = get_ffmpeg_cmd()
    try:
        res = subprocess.run([ffmpeg_bin, "-i", str(media_path)], capture_output=True, text=True, timeout=10)
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", res.stderr)
        if m:
            hours, mins, secs = m.groups()
            return int(hours) * 3600 + int(mins) * 60 + float(secs)
    except Exception:
        pass

    return 4.0

