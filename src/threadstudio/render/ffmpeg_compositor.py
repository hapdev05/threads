"""High-speed FFmpeg compositor (1080x1920 9:16, NVENC GPU auto-detection, 3-channel audio mix)."""
from __future__ import annotations

from functools import lru_cache
import json
import math
from pathlib import Path
import platform
import random
import subprocess
from typing import Any, Callable
import wave

import numpy as np
from PIL import Image

from ..core.ffmpeg_utils import get_ffmpeg_cmd, probe_duration_safe
from ..core.models import (
    LayoutConfig,
    MediaConfig,
    SegmentItem,
    StageSolvedPx,
    VideoJob,
    solve_stage_layout_px,
)

CANVAS_W = 1080
CANVAS_H = 1920
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac"}


class RenderAbortedError(RuntimeError):
    """Raised when FFmpeg composition is cooperatively paused or cancelled."""


def _run_interruptible_ffmpeg(
    cmd: list[str],
    *,
    timeout: float,
    output_file: Path,
    error_prefix: str,
    should_abort: Callable[[], bool] | None = None,
    register_proc: Callable[[subprocess.Popen[str] | None], None] | None = None,
) -> None:
    if should_abort and should_abort():
        raise RenderAbortedError("Đã dừng tiến trình ghép video.")

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if register_proc:
        register_proc(proc)
    try:
        _, stderr_text = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        proc.communicate()
        output_file.unlink(missing_ok=True)
        raise RuntimeError(f"{error_prefix}: quá thời gian xử lý ({int(timeout)}s).") from exc
    finally:
        if register_proc:
            register_proc(None)

    if should_abort and should_abort():
        output_file.unlink(missing_ok=True)
        raise RenderAbortedError("Đã dừng tiến trình ghép video.")

    if proc.returncode != 0 or not output_file.exists():
        output_file.unlink(missing_ok=True)
        tail = (stderr_text or "")[-380:].strip()
        raise RuntimeError(f"{error_prefix}: {tail}")


@lru_cache(maxsize=1)
def nvenc_available() -> bool:
    """Test whether h264_nvenc actually initializes on an NVIDIA GPU."""
    if platform.system() == "Darwin":
        return False
    cmd = [
        get_ffmpeg_cmd(), "-v", "error",
        "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1",
        "-c:v", "h264_nvenc", "-f", "null", "-",
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=8)
        return res.returncode == 0
    except Exception:
        return False


@lru_cache(maxsize=1)
def videotoolbox_available() -> bool:
    """Test whether Apple VideoToolbox hardware H.264 encoder is usable on macOS."""
    if platform.system() != "Darwin":
        return False
    cmd = [
        get_ffmpeg_cmd(), "-v", "error",
        "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1",
        "-c:v", "h264_videotoolbox", "-b:v", "2M", "-pix_fmt", "yuv420p", "-f", "null", "-",
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=8)
        return res.returncode == 0
    except Exception:
        return False


def detect_hardware_encoder() -> dict[str, Any]:
    """Describe the active OS hardware H.264 encoder capability for UI & compositor."""
    sys_name = platform.system().lower()
    if sys_name == "darwin":
        avail = videotoolbox_available()
        return {
            "platform": "darwin",
            "codec": "h264_videotoolbox" if avail else "libx264",
            "available": avail,
            "label": "Apple VideoToolbox (h264_videotoolbox)",
        }
    os_tag = "windows" if sys_name == "windows" else "linux"
    avail = nvenc_available()
    return {
        "platform": os_tag,
        "codec": "h264_nvenc" if avail else "libx264",
        "available": avail,
        "label": "NVIDIA NVENC (h264_nvenc)",
    }


def resolve_video_encoder_args(prefer_hw_accel: bool) -> list[str]:
    """Pick FFmpeg H.264 encoder flags matching OS hardware acceleration support."""
    if prefer_hw_accel:
        if platform.system() == "Darwin" and videotoolbox_available():
            return ["-c:v", "h264_videotoolbox", "-q:v", "65", "-profile:v", "high", "-pix_fmt", "yuv420p"]
        if platform.system() != "Darwin" and nvenc_available():
            return ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "21", "-b:v", "0"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"]


def probe_duration(media_path: Path) -> float:
    return probe_duration_safe(media_path)


def list_media_files(folder: str, exts: set[str]) -> list[Path]:
    if not folder:
        return []
    p = Path(folder)
    if not p.exists() or not p.is_dir():
        return []
    return sorted([f for f in p.iterdir() if f.is_file() and f.suffix.lower() in exts])


def compose_final_video(
    job: VideoJob,
    out_dir: Path,
    *,
    prefer_nvenc: bool = True,
    on_progress: Callable[[str, float], None] | None = None,
    should_abort: Callable[[], bool] | None = None,
    register_proc: Callable[[subprocess.Popen[str] | None], None] | None = None,
) -> Path:
    """Assemble narration, BGM, SFX, looped 3D grid background, random B-roll, and timed cards."""
    if should_abort and should_abort():
        raise RenderAbortedError("Đã dừng ghép video.")

    segments = job.enabled_segments
    if not segments:
        raise RuntimeError("Job không có đoạn nội dung hợp lệ để ghép video.")

    total_dur = max(1.0, segments[-1].end_sec)
    job.total_duration_sec = total_dur

    # 1. Build master audio track (narration + transition SFX + looped BGM)
    if on_progress:
        on_progress("Đang ghép lời đọc & trộn nhạc nền BGM/SFX...", 84.0)
    narration_wav = out_dir / "narration.wav"
    _build_narration_wav(segments, narration_wav, total_dur)

    master_audio_wav = out_dir / "audio" / "master_mix.wav"
    selected_bgm, selected_sfx = _mix_master_audio(
        narration_wav=narration_wav,
        segments=segments,
        media=job.media,
        total_dur=total_dur,
        out_wav=master_audio_wav,
        should_abort=should_abort,
        register_proc=register_proc,
    )

    # 2. Pick background video
    bg_candidates = list_media_files(job.media.bg_video_dir, VIDEO_EXTS)
    if not bg_candidates:
        raise RuntimeError(f"Không tìm thấy video nền (.mp4) trong thư mục: {job.media.bg_video_dir}")
    bg_video = random.choice(bg_candidates)

    # 3. Prepare concatenated muted B-roll stream if `sub_enabled`
    sub_reel_mp4: Path | None = None
    picked_subs: list[str] = []
    if job.layout.sub_enabled:
        sub_candidates = list_media_files(job.media.sub_video_dir, VIDEO_EXTS)
        if sub_candidates:
            if on_progress:
                on_progress("Đang nối video phụ B-roll...", 88.0)
            sub_reel_mp4, picked_subs = _build_sub_video_reel(
                sub_candidates,
                out_dir / "video-phu" / "sub_reel.mp4",
                target_dur=total_dur,
                layout=job.layout,
                should_abort=should_abort,
                register_proc=register_proc,
            )

    # Save diagnostic JSON artifacts matching original Threads Studio's output layout
    (out_dir / "selected-media.json").write_text(
        json.dumps(
            {
                "background": str(bg_video),
                "sub_videos": picked_subs,
                "bgm": selected_bgm,
                "sfx": selected_sfx,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (out_dir / "v2-layout.json").write_text(
        json.dumps(job.layout.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (out_dir / "timeline.json").write_text(
        json.dumps([s.to_dict() for s in segments], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 4. Build single-pass FFmpeg filter_complex graph
    if on_progress:
        on_progress("Đang xuất MP4 1080x1920...", 93.0)
    final_mp4 = out_dir / f"{job.title_slug}.mp4"
    _run_ffmpeg_compositor(
        bg_video=bg_video,
        sub_reel_mp4=sub_reel_mp4,
        master_audio_wav=master_audio_wav,
        segments=segments,
        layout=job.layout,
        total_dur=total_dur,
        final_mp4=final_mp4,
        prefer_nvenc=prefer_nvenc,
        should_abort=should_abort,
        register_proc=register_proc,
    )
    job.output_mp4 = str(final_mp4)
    return final_mp4


def _build_narration_wav(segments: list[SegmentItem], out_wav: Path, total_dur: float, sr: int = 44100) -> None:
    """Place each segment's 44.1kHz stereo WAV onto an exact sample-accurate timeline buffer."""
    total_samples = int(math.ceil(total_dur * sr)) + sr // 4
    timeline_buf = np.zeros((total_samples, 2), dtype=np.int32)

    for seg in segments:
        p = Path(seg.audio_wav_path)
        if not p.exists():
            continue
        with wave.open(str(p), "rb") as wf:
            raw = wf.readframes(wf.getnframes())
            ch = wf.getnchannels()
        arr = np.frombuffer(raw, dtype=np.int16)
        if ch == 2:
            arr = arr.reshape(-1, 2)
        else:
            arr = np.column_stack([arr, arr])

        start_idx = int(round(seg.start_sec * sr))
        end_idx = min(total_samples, start_idx + arr.shape[0])
        copy_len = max(0, end_idx - start_idx)
        if copy_len > 0:
            timeline_buf[start_idx:end_idx] += arr[:copy_len]

    clipped = np.clip(timeline_buf[: int(round(total_dur * sr))], -32768, 32767).astype(np.int16)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(clipped.tobytes())


def _mix_master_audio(
    *,
    narration_wav: Path,
    segments: list[SegmentItem],
    media: MediaConfig,
    total_dur: float,
    out_wav: Path,
    should_abort: Callable[[], bool] | None = None,
    register_proc: Callable[[subprocess.Popen[str] | None], None] | None = None,
) -> tuple[str, list[str]]:
    """Mix narration (100%) + looped BGM (bgm_volume_pct) + transition SFX (sfx_volume_pct)."""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    bgm_files = list_media_files(media.bgm_dir, AUDIO_EXTS) if media.bgm_enabled else []
    sfx_files = list_media_files(media.sfx_dir, AUDIO_EXTS) if media.sfx_enabled else []

    chosen_bgm = str(random.choice(bgm_files)) if bgm_files else ""
    chosen_sfx: list[str] = []

    inputs: list[str] = ["-i", str(narration_wav)]
    filter_parts: list[str] = ["[0:a]volume=1.0[narr]"]
    mix_labels: list[str] = ["[narr]"]
    input_idx = 1

    if chosen_bgm and media.bgm_volume_pct > 0:
        inputs += ["-stream_loop", "-1", "-i", chosen_bgm]
        vol = media.bgm_volume_pct / 100.0
        filter_parts.append(f"[{input_idx}:a]atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,volume={vol:.3f}[bgm]")
        mix_labels.append("[bgm]")
        input_idx += 1

    if sfx_files and media.sfx_volume_pct > 0 and len(segments) > 1:
        vol_sfx = media.sfx_volume_pct / 100.0
        for t_idx, seg in enumerate(segments[1:], start=1):
            sfx_p = random.choice(sfx_files)
            chosen_sfx.append(str(sfx_p))
            delay_ms = max(0, int(round(seg.start_sec * 1000)) - 60)
            inputs += ["-i", str(sfx_p)]
            lbl = f"sfx{t_idx}"
            filter_parts.append(f"[{input_idx}:a]volume={vol_sfx:.3f},adelay={delay_ms}|{delay_ms}[{lbl}]")
            mix_labels.append(f"[{lbl}]")
            input_idx += 1

    ffmpeg_bin = get_ffmpeg_cmd()
    if len(mix_labels) == 1:
        cmd = [ffmpeg_bin, "-y", *inputs, "-c:a", "pcm_s16le", "-t", f"{total_dur:.3f}", str(out_wav)]
    else:
        n_in = len(mix_labels)
        filter_parts.append(
            f"{''.join(mix_labels)}amix=inputs={n_in}:duration=first:dropout_transition=0:normalize=0[aout]"
        )
        cmd = [
            ffmpeg_bin, "-y",
            *inputs,
            "-filter_complex", ";".join(filter_parts),
            "-map", "[aout]",
            "-ar", "44100", "-ac", "2",
            "-c:a", "pcm_s16le",
            "-t", f"{total_dur:.3f}",
            str(out_wav),
        ]

    _run_interruptible_ffmpeg(
        cmd,
        timeout=90.0,
        output_file=out_wav,
        error_prefix="FFmpeg audio mix failed",
        should_abort=should_abort,
        register_proc=register_proc,
    )
    return chosen_bgm, chosen_sfx


def _build_sub_video_reel(
    candidates: list[Path],
    out_mp4: Path,
    *,
    target_dur: float,
    layout: LayoutConfig,
    should_abort: Callable[[], bool] | None = None,
    register_proc: Callable[[subprocess.Popen[str] | None], None] | None = None,
) -> tuple[Path, list[str]]:
    """Stitch random muted B-roll clips scaled/cropped to exact sub-video box dimensions."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    base_box = solve_stage_layout_px(layout, 920, 300, canvas_w=CANVAS_W, canvas_h=CANVAS_H)
    target_w = base_box.sub_w
    target_h = base_box.sub_h

    picked: list[Path] = []
    acc = 0.0
    pool = list(candidates)
    while acc < target_dur + 1.0:
        random.shuffle(pool)
        for clip in pool:
            picked.append(clip)
            acc += max(1.5, min(8.0, probe_duration(clip)))
            if acc >= target_dur + 1.0:
                break

    inputs: list[str] = []
    norm_chains: list[str] = []
    concat_ins: list[str] = []

    for i, clip in enumerate(picked):
        inputs += ["-i", str(clip)]
        if layout.sub_fit == "contain":
            scale_expr = (
                f"scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,"
                f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2:black"
            )
        else:
            scale_expr = (
                f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase,"
                f"crop={target_w}:{target_h}"
            )
        norm_chains.append(f"[{i}:v]fps=24,{scale_expr},setsar=1,format=yuv420p[sv{i}]")
        concat_ins.append(f"[sv{i}]")

    filter_str = ";".join(norm_chains) + f";{''.join(concat_ins)}concat=n={len(picked)}:v=1:a=0[vsub]"
    cmd = [
        get_ffmpeg_cmd(), "-y",
        *inputs,
        "-filter_complex", filter_str,
        "-map", "[vsub]",
        "-t", f"{target_dur:.3f}",
        "-an",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20",
        str(out_mp4),
    ]
    _run_interruptible_ffmpeg(
        cmd,
        timeout=180.0,
        output_file=out_mp4,
        error_prefix="FFmpeg sub-video stitch failed",
        should_abort=should_abort,
        register_proc=register_proc,
    )
    return out_mp4, [str(p) for p in picked]


def _read_card_png_size(card_png_path: str) -> tuple[int, int]:
    """Read rendered card PNG header dimensions lazily without full pixel decode."""
    if card_png_path:
        p = Path(card_png_path)
        if p.is_file():
            try:
                with Image.open(p) as im:
                    if im.width > 0 and im.height > 0:
                        return int(im.width), int(im.height)
            except Exception:
                pass
    return 920, 300


def _build_compositor_filter_graph(
    segments: list[SegmentItem],
    layout: LayoutConfig,
    *,
    has_sub_reel: bool,
    canvas_w: int = CANVAS_W,
    canvas_h: int = CANVAS_H,
) -> tuple[list[str], list[StageSolvedPx]]:
    """Build FFmpeg filter_complex chains with per-segment card clamping & collision-push sub-video Y(t)."""
    next_idx = 2
    sub_idx: int | None = None
    if has_sub_reel:
        sub_idx = next_idx
        next_idx += 1

    boxes: list[StageSolvedPx] = []
    card_entries: list[tuple[int, SegmentItem, StageSolvedPx]] = []
    for seg in segments:
        orig_w, orig_h = _read_card_png_size(seg.card_png_path)
        box = solve_stage_layout_px(layout, orig_w, orig_h, canvas_w=canvas_w, canvas_h=canvas_h)
        boxes.append(box)
        card_entries.append((next_idx, seg, box))
        next_idx += 1

    chains: list[str] = [
        f"[0:v]fps=24,scale={canvas_w}:{canvas_h}:force_original_aspect_ratio=increase,"
        f"crop={canvas_w}:{canvas_h},setsar=1,format=yuv420p[bg]"
    ]
    curr_v = "bg"

    # Overlay secondary B-roll video (with time-varying Y when auto-adjust pushes on tall cards)
    if sub_idx is not None:
        fallback_box = solve_stage_layout_px(layout, 920, 300, canvas_w=canvas_w, canvas_h=canvas_h)
        sub_left = boxes[0].sub_left if boxes else fallback_box.sub_left

        runs: list[tuple[float, int]] = []
        for seg, box in zip(segments, boxes):
            if runs and runs[-1][1] == box.sub_top:
                runs[-1] = (seg.end_sec, box.sub_top)
            else:
                runs.append((seg.end_sec, box.sub_top))

        if len(runs) <= 1:
            sub_y_expr = str(runs[0][1] if runs else fallback_box.sub_top)
        else:
            nested = str(runs[-1][1])
            for end_sec, y_val in reversed(runs[:-1]):
                nested = f"if(lt(t,{end_sec:.3f}),{y_val},{nested})"
            sub_y_expr = f"'{nested}'"

        chains.append(
            f"[{curr_v}][{sub_idx}:v]overlay=x={sub_left}:y={sub_y_expr}:shortest=1[v_with_sub]"
        )
        curr_v = "v_with_sub"

    # Overlay each Threads comment card clamped strictly inside screen bounds
    total_cards = len(card_entries)
    for c_i, (inp_i, seg, box) in enumerate(card_entries):
        scaled_lbl = f"card_s_{c_i}"
        out_lbl = f"v_step_{c_i}"
        chains.append(f"[{inp_i}:v]scale={box.card_w}:{box.card_h}:flags=lanczos[{scaled_lbl}]")
        if c_i < total_cards - 1:
            enable_expr = f"gte(t,{seg.start_sec:.3f})*lt(t,{seg.end_sec:.3f})"
        else:
            enable_expr = f"between(t,{seg.start_sec:.3f},{seg.end_sec:.3f})"
        chains.append(
            f"[{curr_v}][{scaled_lbl}]overlay="
            f"x={box.card_left}:y={box.card_top}:"
            f"eof_action=pass:enable='{enable_expr}'[{out_lbl}]"
        )
        curr_v = out_lbl

    chains.append(f"[{curr_v}]format=yuv420p[vfinal]")
    return chains, boxes


def _run_ffmpeg_compositor(
    *,
    bg_video: Path,
    sub_reel_mp4: Path | None,
    master_audio_wav: Path,
    segments: list[SegmentItem],
    layout: LayoutConfig,
    total_dur: float,
    final_mp4: Path,
    prefer_nvenc: bool,
    should_abort: Callable[[], bool] | None = None,
    register_proc: Callable[[subprocess.Popen[str] | None], None] | None = None,
) -> None:
    inputs: list[str] = [
        "-stream_loop", "-1", "-t", f"{total_dur:.3f}", "-i", str(bg_video),
        "-i", str(master_audio_wav),
    ]
    has_sub_reel = sub_reel_mp4 is not None and sub_reel_mp4.exists()
    if has_sub_reel:
        inputs += ["-i", str(sub_reel_mp4)]

    for seg in segments:
        inputs += ["-loop", "1", "-t", f"{total_dur:.3f}", "-i", str(seg.card_png_path)]

    chains, _ = _build_compositor_filter_graph(
        segments,
        layout,
        has_sub_reel=has_sub_reel,
        canvas_w=CANVAS_W,
        canvas_h=CANVAS_H,
    )

    vcodec = resolve_video_encoder_args(prefer_nvenc)

    cmd = [
        get_ffmpeg_cmd(), "-y",
        *inputs,
        "-filter_complex", ";".join(chains),
        "-map", "[vfinal]",
        "-map", "1:a",
        *vcodec,
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        "-t", f"{total_dur:.3f}",
        str(final_mp4),
    ]
    _run_interruptible_ffmpeg(
        cmd,
        timeout=300.0,
        output_file=final_mp4,
        error_prefix="FFmpeg final render failed",
        should_abort=should_abort,
        register_proc=register_proc,
    )
