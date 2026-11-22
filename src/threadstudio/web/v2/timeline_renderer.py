"""Stateless FFmpeg Timeline Renderer for Web Threads V2.

Reads a flat `TimelineScript` (or `timeline_script.json`) and composites the final MP4 video
strictly from item coordinates, timestamps, durations, loop flags, and volumes — with zero
Threads business logic.
"""
from __future__ import annotations

import logging
from pathlib import Path
import shutil
import subprocess
from typing import Callable

from ...core.ffmpeg_utils import get_ffmpeg_cmd
from ...render.ffmpeg_compositor import (
    RenderAbortedError,
    _run_interruptible_ffmpeg,
    nvenc_available,
    videotoolbox_available,
)
from .models import TimelineItem, TimelineScript

logger = logging.getLogger(__name__)


def _ensure_rounded_mask_png(width: int, height: int, radius_px: int, scratch_dir: Path) -> Path:
    """Create (or reuse) a crisp anti-aliased grayscale rounded-rectangle mask PNG via Skia."""
    import skia

    w = max(2, int(width) + (int(width) % 2))
    h = max(2, int(height) + (int(height) % 2))
    r = max(1, min(int(radius_px), w // 2, h // 2))
    mask_path = scratch_dir / f"_rounded_mask_{w}x{h}_r{r}.png"
    if mask_path.is_file() and mask_path.stat().st_size > 0:
        return mask_path

    surface = skia.Surface(w, h)
    canvas = surface.getCanvas()
    canvas.clear(skia.ColorBLACK)
    paint = skia.Paint(Color=skia.ColorWHITE, AntiAlias=True, Style=skia.Paint.kFill_Style)
    canvas.drawRRect(skia.RRect.MakeRectXY(skia.Rect.MakeWH(float(w), float(h)), float(r), float(r)), paint)
    img = surface.makeImageSnapshot()
    data = img.encodeToData(skia.EncodedImageFormat.kPNG, 100)
    mask_path.write_bytes(bytes(data))
    return mask_path


def _has_audio_stream(media_path: str) -> bool:
    """Return True if the media file contains at least one audio stream."""
    ffprobe_bin = shutil.which("ffprobe")
    if ffprobe_bin:
        cmd = [
            ffprobe_bin,
            "-v", "error",
            "-select_streams", "a:0",
            "-show_entries", "stream=codec_type",
            "-of", "default=noprint_wrappers=1:nokey=1",
            media_path,
        ]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
            return res.returncode == 0 and "audio" in (res.stdout or "").lower()
        except Exception:
            return False

    try:
        res = subprocess.run([get_ffmpeg_cmd(), "-i", media_path], capture_output=True, text=True, timeout=8)
        return "Audio:" in (res.stderr or "")
    except Exception:
        return False


def _choose_video_encoder_args(prefer_nvenc: bool) -> list[str]:
    if prefer_nvenc and nvenc_available():
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "22", "-pix_fmt", "yuv420p"]
    if videotoolbox_available():
        return ["-c:v", "h264_videotoolbox", "-b:v", "6M", "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p"]


def _build_visual_filter(
    input_idx: int,
    item: TimelineItem,
    *,
    fps: int,
    out_label: str,
) -> str:
    w = max(2, int(item.width or 2))
    h = max(2, int(item.height or 2))
    if w % 2 != 0:
        w += 1
    if h % 2 != 0:
        h += 1

    if item.fit == "cover":
        scale_expr = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
    else:
        scale_expr = (
            f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x00000000"
        )

    start = max(0.0, float(item.start_time))
    dur = max(0.05, float(item.duration))

    if item.kind == "video":
        return (
            f"[{input_idx}:v]fps={fps},format=rgba,{scale_expr},"
            f"trim=duration={dur:.3f},setpts=PTS-STARTPTS+{start:.3f}/TB[{out_label}]"
        )
    return (
        f"[{input_idx}:v]format=rgba,{scale_expr},"
        f"trim=duration={dur:.3f},setpts=PTS-STARTPTS+{start:.3f}/TB[{out_label}]"
    )


def _build_audio_filter(
    input_idx: int,
    item: TimelineItem,
    *,
    out_label: str,
) -> str:
    dur = max(0.05, float(item.duration))
    vol = max(0.0, float(item.volume))
    delay_ms = max(0, int(round(float(item.start_time) * 1000.0)))
    return (
        f"[{input_idx}:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
        f"atrim=duration={dur:.3f},asetpts=PTS-STARTPTS,"
        f"volume={vol:.4f},adelay={delay_ms}|{delay_ms}[{out_label}]"
    )


def render_timeline_video(
    script: TimelineScript,
    output_mp4: Path,
    *,
    work_dir: Path | None = None,
    prefer_nvenc: bool = True,
    on_progress: Callable[[str, float], None] | None = None,
    should_abort: Callable[[], bool] | None = None,
    register_proc: Callable[[subprocess.Popen[str] | None], None] | None = None,
) -> Path:
    """Render a flat `TimelineScript` into `output_mp4` using a single FFmpeg filtergraph."""
    if should_abort and should_abort():
        raise RenderAbortedError("Đã dừng tiến trình render timeline.")

    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    scratch_dir = work_dir or output_mp4.parent
    scratch_dir.mkdir(parents=True, exist_ok=True)

    w = int(script.canvas_width or 1080)
    h = int(script.canvas_height or 1920)
    fps = max(15, int(script.fps or 30))
    total_dur = max(0.5, float(script.total_duration or 0.5))

    if on_progress:
        on_progress("Đang biên dịch filtergraph từ timeline_script.json...", 86.0)

    input_args: list[str] = [
        "-f", "lavfi",
        "-i", f"color=c=0x0b0e14:s={w}x{h}:r={fps}:d={total_dur:.3f}",
    ]
    filter_lines: list[str] = ["[0:v]format=rgba[base0]"]
    current_video = "base0"
    audio_labels: list[str] = []

    next_input_idx = 1
    visual_step = 0
    audio_step = 0

    def _apply_optional_radius(v_lbl: str, item: TimelineItem) -> str:
        nonlocal next_input_idx
        rad = int(item.radius_px or 0)
        if rad <= 0:
            return v_lbl
        iw = max(2, int(item.width or 2))
        ih = max(2, int(item.height or 2))
        if iw % 2 != 0:
            iw += 1
        if ih % 2 != 0:
            ih += 1
        mask_png = _ensure_rounded_mask_png(iw, ih, rad, scratch_dir)
        start = max(0.0, float(item.start_time))
        dur = max(0.05, float(item.duration))
        input_args.extend(["-loop", "1", "-t", f"{dur:.3f}", "-i", str(mask_png)])
        m_idx = next_input_idx
        next_input_idx += 1
        rounded_lbl = f"{v_lbl}_rnd"
        m_lbl = f"{v_lbl}_msk"
        filter_lines.append(
            f"[{m_idx}:v]format=gray,trim=duration={dur:.3f},setpts=PTS-STARTPTS+{start:.3f}/TB[{m_lbl}]"
        )
        filter_lines.append(f"[{v_lbl}][{m_lbl}]alphamerge[{rounded_lbl}]")
        return rounded_lbl

    for item in script.items:
        if item.duration <= 0.01 or not item.src:
            continue
        src_path = Path(item.src)
        if not src_path.is_file():
            logger.warning("[TimelineRenderer] Skipping missing asset (%s): %s", item.tag, item.src)
            continue

        dur_s = f"{float(item.duration):.3f}"
        if item.kind == "image":
            input_args.extend(["-loop", "1", "-t", dur_s, "-i", str(src_path)])
            in_idx = next_input_idx
            next_input_idx += 1

            visual_step += 1
            v_lbl = f"v{visual_step}"
            next_base = f"base{visual_step}"
            filter_lines.append(_build_visual_filter(in_idx, item, fps=fps, out_label=v_lbl))
            v_lbl = _apply_optional_radius(v_lbl, item)
            x = int(item.x or 0)
            y = int(item.y or 0)
            end_t = float(item.start_time) + float(item.duration)
            filter_lines.append(
                f"[{current_video}][{v_lbl}]overlay=x={x}:y={y}:"
                f"enable='between(t,{float(item.start_time):.3f},{end_t:.3f})':eof_action=pass[{next_base}]"
            )
            current_video = next_base

        elif item.kind == "video":
            if item.loop:
                input_args.extend(["-stream_loop", "-1", "-t", dur_s, "-i", str(src_path)])
            else:
                input_args.extend(["-t", dur_s, "-i", str(src_path)])
            in_idx = next_input_idx
            next_input_idx += 1

            visual_step += 1
            v_lbl = f"v{visual_step}"
            next_base = f"base{visual_step}"
            filter_lines.append(_build_visual_filter(in_idx, item, fps=fps, out_label=v_lbl))
            v_lbl = _apply_optional_radius(v_lbl, item)
            x = int(item.x or 0)
            y = int(item.y or 0)
            end_t = float(item.start_time) + float(item.duration)
            filter_lines.append(
                f"[{current_video}][{v_lbl}]overlay=x={x}:y={y}:"
                f"enable='between(t,{float(item.start_time):.3f},{end_t:.3f})':eof_action=pass[{next_base}]"
            )
            current_video = next_base

            if float(item.volume) > 0.0 and _has_audio_stream(str(src_path)):
                audio_step += 1
                a_lbl = f"a{audio_step}"
                filter_lines.append(_build_audio_filter(in_idx, item, out_label=a_lbl))
                audio_labels.append(a_lbl)

        elif item.kind == "audio":
            if float(item.volume) <= 0.0:
                continue
            if item.loop:
                input_args.extend(["-stream_loop", "-1", "-t", dur_s, "-i", str(src_path)])
            else:
                input_args.extend(["-t", dur_s, "-i", str(src_path)])
            in_idx = next_input_idx
            next_input_idx += 1

            audio_step += 1
            a_lbl = f"a{audio_step}"
            filter_lines.append(_build_audio_filter(in_idx, item, out_label=a_lbl))
            audio_labels.append(a_lbl)

    # Finalize video stream to yuv420p
    filter_lines.append(f"[{current_video}]format=yuv420p[vout]")

    # Finalize audio mix (or silent stereo track if no audio items)
    if not audio_labels:
        filter_lines.append(
            f"anullsrc=r=44100:cl=stereo,atrim=duration={total_dur:.3f}[aout]"
        )
    elif len(audio_labels) == 1:
        filter_lines.append(
            f"[{audio_labels[0]}]apad=whole_dur={total_dur:.3f},atrim=duration={total_dur:.3f}[aout]"
        )
    else:
        inputs_concat = "".join(f"[{lbl}]" for lbl in audio_labels)
        filter_lines.append(
            f"{inputs_concat}amix=inputs={len(audio_labels)}:duration=longest:"
            f"dropout_transition=0:normalize=0,apad=whole_dur={total_dur:.3f},"
            f"atrim=duration={total_dur:.3f},alimiter=limit=0.95[aout]"
        )

    filtergraph_text = ";\n".join(filter_lines)
    filtergraph_path = scratch_dir / "timeline_filtergraph.txt"
    filtergraph_path.write_text(filtergraph_text, encoding="utf-8")

    encoder_args = _choose_video_encoder_args(prefer_nvenc=prefer_nvenc)
    cmd = [
        get_ffmpeg_cmd(),
        "-y",
        "-v", "error",
        *input_args,
        "-filter_complex", filtergraph_text,
        "-map", "[vout]",
        "-map", "[aout]",
        *encoder_args,
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "44100",
        "-movflags", "+faststart",
        "-t", f"{total_dur:.3f}",
        str(output_mp4),
    ]

    if on_progress:
        on_progress(f"Đang render video ({total_dur:.1f}s, {len(script.items)} timeline items)...", 90.0)

    _run_interruptible_ffmpeg(
        cmd,
        timeout=max(180.0, total_dur * 8.0),
        output_file=output_mp4,
        error_prefix="Lỗi FFmpeg Timeline Renderer",
        should_abort=should_abort,
        register_proc=register_proc,
    )

    if on_progress:
        on_progress(f"Render hoàn tất: {output_mp4.name}", 99.0)

    return output_mp4
