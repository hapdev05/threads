"""Clean bridge integrating Web Threads V2 modules into HeadlessPipeline without modifying Desktop UI."""
from __future__ import annotations

from pathlib import Path
import random
import subprocess
from typing import Callable

from ...core.ffmpeg_utils import probe_duration_safe
from ...core.models import SegmentItem, VideoJob
from ...render.ffmpeg_compositor import AUDIO_EXTS, VIDEO_EXTS
from .card_renderer import render_thread_cards_v2
from .models import ScrapedThread, ThreadNode, TimelineScript
from .script_compiler import CompilerOptions, compile_timeline_script, validate_timeline_script
from .timeline_renderer import render_timeline_video


def ensure_web_v2_script_step(job: VideoJob) -> None:
    """Ensure the dedicated 'script' ('Tạo kịch bản Timeline') step sits right after 'tts' and before 'render'."""
    if not job.steps:
        job.init_pipeline_steps()
    if any(s.get("key") == "script" for s in job.steps):
        return
    step_obj = {
        "key": "script",
        "label": "Tạo kịch bản Timeline",
        "status": "pending",
        "detail": "",
    }
    for idx, s in enumerate(job.steps):
        if s.get("key") == "render":
            job.steps.insert(idx, step_obj)
            return
    job.steps.append(step_obj)


def list_shuffled_media_files(dir_str: str, exts: set[str]) -> list[str]:
    """Return a freshly shuffled list of all matching media files in `dir_str`."""
    if not dir_str:
        return []
    d = Path(dir_str)
    if not d.is_dir():
        return []
    cands = [str(p) for p in sorted(d.iterdir()) if p.is_file() and p.suffix.lower() in exts]
    random.shuffle(cands)
    return cands


def pick_media_file(dir_str: str, exts: set[str]) -> str:
    """Pick one random media file matching `exts` from `dir_str`, or return empty string."""
    cands = list_shuffled_media_files(dir_str, exts)
    return cands[0] if cands else ""


def list_transition_sfx_pool(dir_str: str, *, preferred_max_sec: float = 1.0) -> list[tuple[str, float]]:
    """Return a shuffled pool of (sfx_path, exact_duration) tuples so every transition varies like old code."""
    cands = list_shuffled_media_files(dir_str, AUDIO_EXTS)
    if not cands:
        return []
    measured: list[tuple[str, float]] = []
    for p in cands:
        dur = probe_duration_safe(Path(p))
        if dur > 0.05:
            measured.append((p, dur))
    if not measured:
        return []
    short_ones = [(p, d) for p, d in measured if d <= preferred_max_sec]
    pool = short_ones if short_ones else measured
    random.shuffle(pool)
    return pool


def scraped_thread_to_segments(thread: ScrapedThread) -> list[SegmentItem]:
    """Project a V2 ScrapedThread tree into SegmentItems for normalization, review modal & metadata."""
    segments: list[SegmentItem] = []
    for node in thread.iter_all_nodes():
        img_urls = [m.url for m in node.media if m.kind == "image" and m.url]
        img_locals = [m.local_path for m in node.media if m.kind == "image" and m.local_path]
        segments.append(
            SegmentItem(
                seg_id=node.node_id,
                is_root_post=(node.role == "root"),
                username=node.username,
                avatar_url=node.avatar_url,
                avatar_local=node.avatar_local,
                raw_text=node.raw_text,
                spoken_text=node.spoken_text or node.raw_text,
                image_urls=img_urls,
                image_locals=img_locals,
                likes=node.likes,
                replies=node.replies_count,
                reposts=node.reposts,
                enabled=node.enabled,
            )
        )
    return segments


def sync_segments_back_to_thread(thread: ScrapedThread, segments: list[SegmentItem]) -> None:
    """Sync normalized/edited text and enabled flags from `VideoJob.segments` back to `ScrapedThread`."""
    by_id = {s.seg_id: s for s in segments}
    for node in thread.iter_all_nodes():
        seg = by_id.get(node.node_id)
        if seg is None:
            continue
        node.raw_text = seg.raw_text
        node.spoken_text = seg.spoken_text or seg.raw_text
        node.enabled = bool(seg.enabled)


def build_chunk_tts_segments(thread: ScrapedThread) -> list[SegmentItem]:
    """Create one SegmentItem per rendered TextChunk so TTSRouter synthesizes each chunk cleanly."""
    chunk_segs: list[SegmentItem] = []
    for node in thread.iter_all_nodes():
        if not node.enabled:
            continue
        for chunk in node.chunks:
            chunk_segs.append(
                SegmentItem(
                    seg_id=chunk.chunk_id,
                    is_root_post=(node.role == "root" and chunk.chunk_id == node.chunks[0].chunk_id),
                    username=node.username,
                    raw_text=chunk.raw_text,
                    spoken_text=chunk.spoken_text or chunk.raw_text,
                    card_png_path=chunk.card_png_path,
                    enabled=True,
                )
            )
    return chunk_segs


def apply_chunk_tts_results(thread: ScrapedThread, chunk_segs: list[SegmentItem]) -> None:
    """Copy synthesized WAV paths and exact audio file durations back onto each TextChunk."""
    by_id = {s.seg_id: s for s in chunk_segs}
    for node in thread.iter_all_nodes():
        for chunk in node.chunks:
            seg = by_id.get(chunk.chunk_id)
            if seg is None:
                continue
            chunk.audio_path = seg.audio_wav_path
            exact_dur = 0.0
            if seg.audio_wav_path and Path(seg.audio_wav_path).is_file():
                exact_dur = probe_duration_safe(Path(seg.audio_wav_path))
            if exact_dur <= 0.0:
                exact_dur = float(seg.duration_sec or (seg.end_sec - seg.start_sec))
            chunk.audio_duration_sec = max(0.3, exact_dur)


def compile_v2_timeline_step(
    job: VideoJob,
    thread: ScrapedThread,
    out_dir: Path,
) -> TimelineScript:
    """Step 6 ('script'): Pin assets, compile flat TimelineScript, validate fail-fast, atomic-write JSON."""
    bg_video = pick_media_file(job.media.bg_video_dir, VIDEO_EXTS)
    fallback_subs = (
        list_shuffled_media_files(job.media.sub_video_dir, VIDEO_EXTS)
        if job.layout.sub_enabled
        else []
    )
    bgm_path = (
        pick_media_file(job.media.bgm_dir, AUDIO_EXTS)
        if (job.media.bgm_enabled and job.media.bgm_volume_pct > 0)
        else ""
    )
    if job.media.sfx_enabled and job.media.sfx_volume_pct > 0:
        sfx_pool = list_transition_sfx_pool(job.media.sfx_dir)
    else:
        sfx_pool = []

    options = CompilerOptions(
        layout=job.layout,
        fallback_sub_video_enabled=bool(job.layout.sub_enabled),
        fallback_sub_video_paths=tuple(fallback_subs),
        bg_video_path=bg_video,
        bgm_path=bgm_path,
        bgm_volume=max(0.0, float(job.media.bgm_volume_pct) / 100.0) if job.media.bgm_enabled else 0.0,
        sfx_pool=tuple(sfx_pool),
        sfx_volume=max(0.0, float(job.media.sfx_volume_pct) / 100.0) if job.media.sfx_enabled else 0.0,
    )

    script = compile_timeline_script(thread, options)
    validate_timeline_script(script, check_files_exist=True)
    script.save_json(out_dir / "timeline_script.json")
    job.total_duration_sec = round(float(script.total_duration), 3)
    return script


def render_v2_timeline_step(
    job: VideoJob,
    out_dir: Path,
    *,
    prefer_nvenc: bool = True,
    on_progress: Callable[[str, float], None] | None = None,
    should_abort: Callable[[], bool] | None = None,
    register_proc: Callable[[subprocess.Popen[str] | None], None] | None = None,
) -> Path:
    """Step 7 ('render'): Load pinned `timeline_script.json` and execute stateless FFmpeg render."""
    script_path = out_dir / "timeline_script.json"
    if not script_path.is_file():
        raise FileNotFoundError(f"Thiếu file kịch bản timeline: {script_path}")

    script = TimelineScript.load_json(script_path)
    validate_timeline_script(script, check_files_exist=True)

    final_mp4 = out_dir / f"{job.title_slug or 'threads_video'}.mp4"
    render_timeline_video(
        script,
        final_mp4,
        work_dir=out_dir,
        prefer_nvenc=prefer_nvenc,
        on_progress=on_progress,
        should_abort=should_abort,
        register_proc=register_proc,
    )

    job.total_duration_sec = round(float(script.total_duration), 3)
    job.output_mp4_path = str(final_mp4)
    return final_mp4
