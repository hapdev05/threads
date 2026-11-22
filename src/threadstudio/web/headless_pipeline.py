"""Pure-Python multi-stage batch video orchestrator with Checkpoint Resume, Pause, Retry & Persistence."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import logging
from pathlib import Path
import subprocess
import threading
from typing import Any, Callable

from ..ai.metadata_generator import (
    build_heuristic_metadata,
    generate_high_ctr_metadata,
    load_segments_for_output_video,
)
from ..ai.text_normalizer import normalize_segments_batch
from ..core.config import AppSettings
from ..core.models import JobStage, VideoJob
from ..render.ffmpeg_compositor import RenderAbortedError, compose_final_video
from ..scrapers.threads_scraper import parse_manual_script
from ..tts.router import TTSAbortedError, TTSRouter, format_tts_error, wav_duration_sec
from .card_renderer_skia import render_cards_for_job_skia
from .v2.card_renderer import render_thread_cards_v2
from .v2.models import ScrapedThread
from .v2.pipeline_bridge import (
    apply_chunk_tts_results,
    build_chunk_tts_segments,
    compile_v2_timeline_step,
    ensure_web_v2_script_step,
    render_v2_timeline_step,
    scraped_thread_to_segments,
    sync_segments_back_to_thread,
)
from .v2.scraper import scrape_threads_v2

logger = logging.getLogger("threadstudio.web")

ACTIVE_STAGES = {
    JobStage.QUEUED.value,
    JobStage.SCRAPING.value,
    JobStage.NORMALIZING.value,
    JobStage.GENERATING_METADATA.value,
    JobStage.SYNTHESIZING.value,
    JobStage.RENDERING.value,
}


class _JobAbortedSignal(RuntimeError):
    """Internal control-flow signal raised when a worker token is superseded by pause/cancel."""


class HeadlessPipelineManager:
    """Coordinates concurrent multi-stage video jobs with checkpoint resume, pause, cancel & disk persistence."""

    def __init__(
        self,
        settings: AppSettings,
        *,
        store_path: Path | None = None,
        prepare_env_fn: Callable[[], None] | None = None,
        on_job_changed: Callable[[VideoJob], None] | None = None,
        on_review_ready: Callable[[VideoJob], None] | None = None,
        on_job_finished: Callable[[VideoJob, str], None] | None = None,
    ) -> None:
        self.settings = settings
        self.store_path = store_path or (self.settings.user_data_dir() / "web_gen_jobs.json")
        self._prepare_env_fn = prepare_env_fn
        self._on_job_changed = on_job_changed
        self._on_review_ready = on_review_ready
        self._on_job_finished = on_job_finished

        self.jobs: dict[str, VideoJob] = {}
        self.job_order: list[str] = []  # oldest first; reversed when listing newest first
        self._paused: set[str] = set()
        self._cancelled: set[str] = set()
        self._run_tokens: dict[str, int] = {}
        self._active_procs: dict[str, subprocess.Popen[str]] = {}
        self._lock = threading.Lock()

        self._executor = ThreadPoolExecutor(max_workers=12, thread_name_prefix="web-ts-worker")
        self._scrape_sem = threading.Semaphore(max(1, self.settings.max_scrape_workers))
        self._ai_sem = threading.Semaphore(max(1, self.settings.max_ai_workers))
        self._tts_sem = threading.Semaphore(max(1, self.settings.max_tts_workers))
        self._render_sem = threading.Semaphore(max(1, self.settings.max_render_workers))

        self._load_persisted_jobs()

    def update_concurrency(self) -> None:
        """Rebuild stage semaphores live after runtime settings changes."""
        with self._lock:
            self._scrape_sem = threading.Semaphore(max(1, self.settings.max_scrape_workers))
            self._ai_sem = threading.Semaphore(max(1, self.settings.max_ai_workers))
            self._tts_sem = threading.Semaphore(max(1, self.settings.max_tts_workers))
            self._render_sem = threading.Semaphore(max(1, self.settings.max_render_workers))

    # ---- Persistence & Subprocess Lifecycle ----

    def _load_persisted_jobs(self) -> None:
        if not self.store_path.is_file():
            return
        try:
            raw = json.loads(self.store_path.read_text(encoding="utf-8"))
            items = raw.get("jobs", []) if isinstance(raw, dict) else []
            dirty = False
            for item in items[-120:]:
                if not isinstance(item, dict):
                    continue
                job = VideoJob.from_storage_dict(item)
                if job.stage in ACTIVE_STAGES:
                    job.stage = JobStage.PAUSED.value
                    job.status_detail = "Tạm dừng do khởi động lại server — bấm Tiếp tục để chạy nối"
                    for st in job.steps:
                        if st.get("status") in ("running", "waiting"):
                            st["status"] = "waiting"
                            st["detail"] = "Đã tạm dừng"
                    job.append_log("Server khởi động lại — đã bảo toàn các bước hoàn tất, sẵn sàng chạy nối tiếp.")
                    self._paused.add(job.job_id)
                    dirty = True
                elif job.stage == JobStage.PAUSED.value:
                    self._paused.add(job.job_id)
                elif job.stage == JobStage.CANCELLED.value:
                    self._cancelled.add(job.job_id)
                self.jobs[job.job_id] = job
                if job.job_id not in self.job_order:
                    self.job_order.append(job.job_id)
                self._run_tokens[job.job_id] = 0
            if dirty:
                self._save_locked()
        except Exception as exc:
            logger.warning("Không thể đọc web_gen_jobs.json (%s) — khởi tạo hàng đợi trống.", exc)

    def _save_locked(self) -> None:
        try:
            self.store_path.parent.mkdir(parents=True, exist_ok=True)
            ordered_ids = [jid for jid in self.job_order if jid in self.jobs][-120:]
            payload = {
                "version": 1,
                "jobs": [self.jobs[jid].to_storage_dict() for jid in ordered_ids],
            }
            tmp_path = self.store_path.with_suffix(".json.tmp")
            tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp_path.replace(self.store_path)
        except Exception as exc:
            logger.warning("Không thể lưu web_gen_jobs.json: %s", exc)

    def save_state(self) -> None:
        with self._lock:
            self._save_locked()

    def _bump_token_locked(self, job_id: str) -> int:
        nxt = self._run_tokens.get(job_id, 0) + 1
        self._run_tokens[job_id] = nxt
        return nxt

    def _is_token_current(self, job_id: str, token: int) -> bool:
        with self._lock:
            return (
                job_id in self.jobs
                and self._run_tokens.get(job_id, -1) == token
                and job_id not in self._paused
                and job_id not in self._cancelled
            )

    def _check_abort(self, job_id: str, token: int) -> None:
        if not self._is_token_current(job_id, token):
            raise _JobAbortedSignal()

    def _register_proc(self, job_id: str, token: int, proc: subprocess.Popen[str] | None) -> None:
        kill_immediately = False
        with self._lock:
            if proc is None:
                self._active_procs.pop(job_id, None)
                return
            if self._run_tokens.get(job_id, -1) != token or job_id in self._paused or job_id in self._cancelled:
                kill_immediately = True
            else:
                self._active_procs[job_id] = proc
        if kill_immediately and proc is not None:
            self._terminate_proc_safe(proc)

    @staticmethod
    def _terminate_proc_safe(proc: subprocess.Popen[str]) -> None:
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        except Exception:
            pass

    def _kill_job_proc_locked(self, job_id: str) -> subprocess.Popen[str] | None:
        return self._active_procs.pop(job_id, None)

    def _emit_job_changed(self, job_id: str, *, persist: bool = False) -> None:
        if persist:
            self.save_state()
        if self._on_job_changed and job_id in self.jobs:
            self._on_job_changed(self.jobs[job_id])

    def _emit_review_ready(self, job_id: str) -> None:
        if self._on_review_ready and job_id in self.jobs:
            self._on_review_ready(self.jobs[job_id])

    def _emit_job_finished(self, job_id: str, mp4_path: str) -> None:
        if self._on_job_finished and job_id in self.jobs:
            self._on_job_finished(self.jobs[job_id], mp4_path)

    @staticmethod
    def _step_status(job: VideoJob, key: str) -> str:
        for st in job.steps:
            if st.get("key") == key:
                return str(st.get("status") or "pending")
        return "pending"

    @staticmethod
    def _mark_active_step(job: VideoJob, new_status: str, detail: str) -> None:
        for step in job.steps:
            if step.get("status") in ("running", "waiting"):
                step["status"] = new_status
                step["detail"] = detail[:90]
                return

    # ---- Public Queue Controls ----

    def enqueue_jobs(self, jobs: list[VideoJob]) -> None:
        if self._prepare_env_fn:
            self._prepare_env_fn()
        tokens: list[tuple[str, int]] = []
        with self._lock:
            for job in jobs:
                if not job.steps:
                    job.init_pipeline_steps()
                if not job.logs:
                    job.append_log(f"Đã xếp vào hàng đợi ({job.source_url or 'kịch bản nhập tay'})")
                self._paused.discard(job.job_id)
                self._cancelled.discard(job.job_id)
                self.jobs[job.job_id] = job
                if job.job_id not in self.job_order:
                    self.job_order.append(job.job_id)
                tok = self._bump_token_locked(job.job_id)
                tokens.append((job.job_id, tok))
            self._save_locked()

        for jid, tok in tokens:
            self._emit_job_changed(jid)
            self._executor.submit(self._run_job_from_checkpoint, jid, tok)

    def approve_and_render(self, job_id: str) -> None:
        if self._prepare_env_fn:
            self._prepare_env_fn()
        with self._lock:
            job = self.jobs.get(job_id)
            if not job or job.stage != JobStage.AWAITING_REVIEW.value:
                return
            self._paused.discard(job_id)
            self._cancelled.discard(job_id)
            job.ensure_root_first()
            job.update_step("review", "done", f"Đã duyệt ({len(job.enabled_segments)} đoạn)")
            job.append_log(f"Đã duyệt kịch bản ({len(job.enabled_segments)} đoạn) — chuyển sang xuất video.")
            job.stage = (
                JobStage.GENERATING_METADATA.value
                if job.generate_high_ctr_metadata
                else JobStage.SYNTHESIZING.value
            )
            job.progress_pct = max(job.progress_pct, 50.0)
            job.status_detail = "Đã duyệt — đang xếp hàng xử lý tiếp..."
            tok = self._bump_token_locked(job_id)
            self._save_locked()

        self._emit_job_changed(job_id)
        self._executor.submit(self._run_job_from_checkpoint, job_id, tok)

    def pause_job(self, job_id: str) -> VideoJob:
        proc_to_kill: subprocess.Popen[str] | None = None
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                raise KeyError("Không tìm thấy job tạo video.")
            if job.stage in (JobStage.COMPLETED.value, JobStage.CANCELLED.value, JobStage.PAUSED.value):
                return job
            self._paused.add(job_id)
            self._bump_token_locked(job_id)
            proc_to_kill = self._kill_job_proc_locked(job_id)
            job.stage = JobStage.PAUSED.value
            job.status_detail = "Đã tạm dừng — bấm Tiếp tục để chạy nối"
            self._mark_active_step(job, "waiting", "Đã tạm dừng")
            job.append_log("Đã tạm dừng job (bảo toàn toàn bộ dữ liệu các bước đã xong).")
            self._save_locked()

        if proc_to_kill is not None:
            self._terminate_proc_safe(proc_to_kill)
        self._emit_job_changed(job_id)
        return job

    def resume_job(self, job_id: str, *, from_scratch: bool = False) -> VideoJob:
        if self._prepare_env_fn:
            self._prepare_env_fn()
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                raise KeyError("Không tìm thấy job tạo video.")
            if job.stage in ACTIVE_STAGES and not from_scratch:
                return job

            proc_to_kill = self._kill_job_proc_locked(job_id)
            self._paused.discard(job_id)
            self._cancelled.discard(job_id)
            job.error_message = ""

            if from_scratch:
                # Clean cached audio files if output_dir exists so everything regenerates cleanly
                if job.output_dir:
                    audio_dir = Path(job.output_dir) / "audio"
                    if audio_dir.is_dir():
                        for wf in audio_dir.glob("*.wav"):
                            wf.unlink(missing_ok=True)
                job.segments = []
                job.generated_title = ""
                job.generated_description = ""
                job.generated_keywords = []
                job.total_duration_sec = 0.0
                job.output_mp4 = ""
                job.progress_pct = 0.0
                job.init_pipeline_steps()
                job.stage = JobStage.QUEUED.value
                job.status_detail = "Đang chạy lại mới từ đầu..."
                job.append_log("Yêu cầu chạy lại mới toàn bộ từ đầu.")
            else:
                # Reset any error/paused step back to pending so checkpoint runner resumes right there
                for st in job.steps:
                    if st.get("status") in ("error", "running", "waiting"):
                        st["status"] = "pending"
                        if st.get("detail") in ("Đã tạm dừng", "Đã dừng", "Đã hủy"):
                            st["detail"] = ""
                job.stage = JobStage.QUEUED.value
                job.status_detail = "Đang tiếp tục từ bước dở dang..."
                job.append_log("Tiếp tục chạy nối từ checkpoint gần nhất...")

            tok = self._bump_token_locked(job_id)
            self._save_locked()

        if proc_to_kill is not None:
            self._terminate_proc_safe(proc_to_kill)
        self._emit_job_changed(job_id)
        self._executor.submit(self._run_job_from_checkpoint, job_id, tok)
        return job

    def cancel_job(self, job_id: str) -> VideoJob:
        proc_to_kill: subprocess.Popen[str] | None = None
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                raise KeyError("Không tìm thấy job tạo video.")
            self._cancelled.add(job_id)
            self._paused.discard(job_id)
            self._bump_token_locked(job_id)
            proc_to_kill = self._kill_job_proc_locked(job_id)
            if job.stage != JobStage.COMPLETED.value:
                job.stage = JobStage.CANCELLED.value
                job.status_detail = "Đã hủy theo yêu cầu"
                self._mark_active_step(job, "error", "Đã hủy")
                job.append_log("Đã hủy job theo yêu cầu người dùng.")
                self._save_locked()

        if proc_to_kill is not None:
            self._terminate_proc_safe(proc_to_kill)
        self._emit_job_changed(job_id)
        return job

    def delete_job(self, job_id: str) -> bool:
        proc_to_kill: subprocess.Popen[str] | None = None
        with self._lock:
            if job_id not in self.jobs:
                return False
            self._cancelled.add(job_id)
            self._paused.discard(job_id)
            self._bump_token_locked(job_id)
            proc_to_kill = self._kill_job_proc_locked(job_id)
            del self.jobs[job_id]
            self.job_order = [jid for jid in self.job_order if jid != job_id]
            self._run_tokens.pop(job_id, None)
            self._save_locked()

        if proc_to_kill is not None:
            self._terminate_proc_safe(proc_to_kill)
        return True

    def clear_finished_jobs(self) -> list[str]:
        removed: list[str] = []
        with self._lock:
            for jid in list(self.job_order):
                job = self.jobs.get(jid)
                if job and job.stage in (JobStage.COMPLETED.value, JobStage.CANCELLED.value):
                    del self.jobs[jid]
                    self._paused.discard(jid)
                    self._cancelled.discard(jid)
                    self._run_tokens.pop(jid, None)
                    removed.append(jid)
            if removed:
                removed_set = set(removed)
                self.job_order = [jid for jid in self.job_order if jid not in removed_set]
                self._save_locked()
        return removed

    # ---- Unified Checkpoint-Aware Pipeline Runner ----

    def _run_job_from_checkpoint(self, job_id: str, token: int) -> None:
        job = self.jobs.get(job_id)
        if not job or not self._is_token_current(job_id, token):
            return

        try:
            if not job.steps:
                job.init_pipeline_steps()
            out_dir = job.ensure_output_dir(self.settings.resolved_output_root())

            # Recover segments from disk if job was reloaded and segments list is empty
            if not job.segments:
                disk_segs = load_segments_for_output_video(out_dir)
                if disk_segs:
                    job.segments = disk_segs
                    job.ensure_root_first()

            # =========================================================
            # STAGE 1: Scrape Threads or Parse Manual Script
            # =========================================================
            scrape_done = self._step_status(job, "scrape") == "done" and len(job.segments) > 0
            if not scrape_done:
                self._check_abort(job_id, token)
                job.update_step("scrape", "waiting", "Chờ luồng cào...")
                job.status_detail = "Đang chờ luồng cào Threads..."
                job.progress_pct = max(job.progress_pct, 4.0)
                self._emit_job_changed(job_id)

                with self._scrape_sem:
                    self._check_abort(job_id, token)
                    job.stage = JobStage.SCRAPING.value
                    job.progress_pct = max(job.progress_pct, 10.0)
                    job.status_detail = "Đang lấy bài gốc & bình luận Threads..."
                    job.update_step("scrape", "running", "Đang mở trang...")
                    job.append_log("Bắt đầu cào bài viết & bình luận trên Threads...")
                    self._emit_job_changed(job_id)

                    def _on_scrape_progress(msg: str, pct: float) -> None:
                        if not self._is_token_current(job_id, token):
                            return
                        job.progress_pct = max(job.progress_pct, pct)
                        job.status_detail = msg
                        job.update_step("scrape", "running", msg)
                        self._emit_job_changed(job_id)

                    if job.manual_script.strip():
                        slug, segments = parse_manual_script(job.manual_script)
                    else:
                        scraped_tree = scrape_threads_v2(
                            job.source_url,
                            media_cache_dir=out_dir / "media-cache",
                            comment_mode=job.comment_mode,
                            max_comments=job.max_comments,
                            on_progress=_on_scrape_progress,
                        )
                        scraped_tree.save_json(out_dir / "thread_tree.json")
                        slug = scraped_tree.slug
                        segments = scraped_thread_to_segments(scraped_tree)

                    self._check_abort(job_id, token)
                    job.title_slug = slug
                    job.segments = segments
                    job.ensure_root_first()
                    (out_dir / "content.json").write_text(
                        json.dumps([s.to_dict() for s in job.segments], ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    cmt_count = sum(1 for s in job.segments if not s.is_root_post)
                    scrape_summary = f"Bài gốc + {cmt_count} bình luận"
                    job.progress_pct = max(job.progress_pct, 26.0)
                    job.status_detail = f"Đã cào xong ({scrape_summary})"
                    job.update_step("scrape", "done", scrape_summary)
                    job.append_log(
                        f"Thu thập xong {scrape_summary} (@{job.segments[0].username if job.segments else 'threads'})."
                    )
                    self._emit_job_changed(job_id, persist=True)

            # =========================================================
            # STAGE 2: Layered Teencode Normalization + Preview Cards
            # =========================================================
            self._check_abort(job_id, token)
            off_already_done = self._step_status(job, "offline_norm") in ("done", "skipped")
            ai_already_done = self._step_status(job, "ai_norm") in ("done", "skipped")
            need_norm = not (off_already_done and ai_already_done)

            if need_norm:
                if job.use_offline_normalizer or job.use_ai_normalizer:
                    job.status_detail = "Đang chờ luồng xử lý từ viết tắt..."
                    self._emit_job_changed(job_id)

                with self._ai_sem:
                    self._check_abort(job_id, token)
                    job.stage = JobStage.NORMALIZING.value
                    job.progress_pct = max(job.progress_pct, 30.0)
                    job.status_detail = "Đang xử lý từ viết tắt & dựng thẻ xem trước..."
                    self._emit_job_changed(job_id)

                    def _on_norm_step(step_key: str, status: str, detail: str) -> None:
                        if not self._is_token_current(job_id, token):
                            return
                        # Preserve already-'done' offline step if only retrying AI step
                        if step_key == "offline_norm" and off_already_done:
                            return
                        job.update_step(step_key, status, detail)
                        if status == "running":
                            job.status_detail = detail
                            job.progress_pct = max(job.progress_pct, 33.0 if step_key == "offline_norm" else 38.0)
                            job.append_log(detail)
                        elif status in ("done", "warning"):
                            job.progress_pct = max(job.progress_pct, 36.0 if step_key == "offline_norm" else 42.0)
                            prefix = "⚠ " if status == "warning" else ""
                            label = "Từ điển offline" if step_key == "offline_norm" else "Gemini AI"
                            job.append_log(f"{prefix}{label}: {detail}")
                        self._emit_job_changed(job_id)

                    uses_vieneu = any(v.startswith("vieneu:") for v in job.selected_voices)
                    trans_map = normalize_segments_batch(
                        job.segments,
                        gemini_api_key=self.settings.gemini_api_key,
                        gemini_model=self.settings.gemini_model,
                        include_emotion_cues=uses_vieneu,
                        use_offline=job.use_offline_normalizer,
                        use_ai=job.use_ai_normalizer,
                        settings=self.settings,
                        on_step_event=_on_norm_step,
                    )
                    self._check_abort(job_id, token)
                    (out_dir / "translation.json").write_text(
                        json.dumps(trans_map, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )

                    job.status_detail = "Đang dựng ảnh thẻ xem trước..."
                    job.progress_pct = max(job.progress_pct, 44.0)
                    self._emit_job_changed(job_id)

                    router = self._make_tts_router()
                    router.assign_voices(job.segments, job.selected_voices, job.voice_assign_mode)
                    job.ensure_root_first()
                    render_cards_for_job_skia(job.segments, job.layout, out_dir / "cards")
                    self._emit_job_changed(job_id, persist=True)

            # =========================================================
            # CHECKPOINT: Optional Script Review Gate
            # =========================================================
            self._check_abort(job_id, token)
            if job.require_review and self._step_status(job, "review") != "done":
                job.stage = JobStage.AWAITING_REVIEW.value
                job.progress_pct = max(job.progress_pct, 48.0)
                job.status_detail = f"Chờ duyệt kịch bản ({len(job.enabled_segments)} đoạn)"
                job.update_step("review", "waiting", f"Chờ duyệt ({len(job.enabled_segments)} đoạn)")
                job.append_log("Tạm dừng chờ bạn duyệt kịch bản trước khi xuất MP4.")
                self._emit_job_changed(job_id, persist=True)
                self._emit_review_ready(job_id)
                return

            # Persist finalized segments & translations before synthesis/render
            job.ensure_root_first()
            (out_dir / "content-reviewed.json").write_text(
                json.dumps([s.to_dict() for s in job.segments], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            (out_dir / "translation-reviewed.json").write_text(
                json.dumps({s.seg_id: s.spoken_text for s in job.segments}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

            # =========================================================
            # STAGE 2.5: High-CTR Metadata Generation
            # =========================================================
            self._check_abort(job_id, token)
            if job.generate_high_ctr_metadata:
                meta_already_done = self._step_status(job, "metadata") == "done" and bool(job.generated_title.strip())
                if not meta_already_done:
                    job.update_step("metadata", "waiting", "Chờ luồng AI...")
                    self._emit_job_changed(job_id)
                    with self._ai_sem:
                        self._check_abort(job_id, token)
                        job.stage = JobStage.GENERATING_METADATA.value
                        job.progress_pct = max(job.progress_pct, 54.0)
                        job.status_detail = "Đang đọc kịch bản tạo Title, Mô tả & Hashtag High CTR..."
                        job.update_step("metadata", "running", "Đang tạo Title, Mô tả & Hashtag...")
                        job.append_log("Đang phân tích kịch bản tạo Metadata High CTR bằng AI...")
                        self._emit_job_changed(job_id)

                        meta = generate_high_ctr_metadata(
                            segments=job.enabled_segments,
                            video_filename=f"{job.title_slug}.mp4",
                            settings=self.settings,
                            require_ai=False,
                        )
                        self._check_abort(job_id, token)
                        job.generated_title = meta.title
                        job.generated_description = meta.description
                        job.generated_keywords = list(meta.keywords)
                        (out_dir / "ai-metadata.json").write_text(
                            json.dumps(meta.to_dict(), ensure_ascii=False, indent=2),
                            encoding="utf-8",
                        )
                        meta_status = "done" if meta.used_ai else "warning"
                        meta_note = (
                            f"AI · {len(meta.keywords)} hashtag"
                            if meta.used_ai
                            else f"Dùng bản tiêu chuẩn ({len(meta.keywords)} hashtag)"
                        )
                        job.progress_pct = max(job.progress_pct, 58.0)
                        job.status_detail = f"Đã tạo Metadata ({meta_note})"
                        job.update_step("metadata", meta_status, meta_note)
                        job.append_log(f"Đã tạo Metadata ({meta_note}): \"{meta.title}\"")
                        self._emit_job_changed(job_id, persist=True)
            else:
                if not job.generated_title.strip():
                    meta = build_heuristic_metadata(
                        job.enabled_segments,
                        video_filename=f"{job.title_slug}.mp4",
                    )
                    job.generated_title = meta.title
                    job.generated_description = meta.description
                    job.generated_keywords = list(meta.keywords)
                job.update_step("metadata", "skipped", "Đã tắt")

            # =========================================================
            # STAGE 3: Styled Cards + Multi-Voice TTS (with WAV Cache Reuse)
            # =========================================================
            self._check_abort(job_id, token)
            enabled_segs = job.enabled_segments
            tts_all_cached = (
                self._step_status(job, "tts") == "done"
                and bool(enabled_segs)
                and all(
                    s.audio_wav_path
                    and Path(s.audio_wav_path).is_file()
                    and Path(s.audio_wav_path).stat().st_size > 1024
                    and s.end_sec > 0
                    and s.card_png_path
                    and Path(s.card_png_path).is_file()
                    for s in enabled_segs
                )
            )

            if not tts_all_cached:
                job.update_step("tts", "waiting", "Chờ luồng TTS...")
                self._emit_job_changed(job_id)

                with self._tts_sem:
                    self._check_abort(job_id, token)
                    enabled_count = len(enabled_segs)
                    # Count pre-existing valid WAVs so user sees instant resume count!
                    audio_dir = out_dir / "audio"
                    cached_wav_count = 0
                    for idx_s, seg_s in enumerate(enabled_segs):
                        cand_wav = audio_dir / f"{idx_s:02d}_{seg_s.seg_id}.wav"
                        if cand_wav.is_file() and cand_wav.stat().st_size > 1024:
                            try:
                                if wav_duration_sec(cand_wav) >= 0.25:
                                    cached_wav_count += 1
                            except Exception:
                                pass

                    job.stage = JobStage.SYNTHESIZING.value
                    job.progress_pct = max(job.progress_pct, 62.0)
                    init_tts_note = f"{cached_wav_count}/{enabled_count} đoạn"
                    job.status_detail = f"Đang dựng thẻ & tạo giọng đọc AI ({init_tts_note})..."
                    job.update_step("tts", "running", init_tts_note)
                    if cached_wav_count > 0:
                        job.append_log(
                            f"Kế thừa {cached_wav_count}/{enabled_count} file giọng đọc sẵn có, đọc tiếp phần còn thiếu..."
                        )
                    else:
                        job.append_log(f"Bắt đầu dựng thẻ PNG & tổng hợp giọng đọc cho {enabled_count} đoạn...")
                    self._emit_job_changed(job_id)

                    router = self._make_tts_router()
                    tree_json = out_dir / "thread_tree.json"
                    if tree_json.is_file():
                        scraped_tree = ScrapedThread.load_json(tree_json)
                        sync_segments_back_to_thread(scraped_tree, job.segments)
                        render_thread_cards_v2(scraped_tree, job.layout, out_dir / "styled-cards")
                        chunk_segs = build_chunk_tts_segments(scraped_tree)
                        router.assign_voices(chunk_segs, job.selected_voices, job.voice_assign_mode)

                        def _on_tts_progress_v2(done_n: int, total_n: int) -> None:
                            if not self._is_token_current(job_id, token):
                                return
                            ratio = (done_n / total_n) if total_n > 0 else 1.0
                            job.progress_pct = max(job.progress_pct, round(62.0 + ratio * 18.0, 1))
                            job.status_detail = f"Đang tạo giọng đọc AI ({done_n}/{total_n} đoạn)..."
                            job.update_step("tts", "running", f"{done_n}/{total_n} đoạn")
                            self._emit_job_changed(job_id)

                        total_dur = router.synthesize_segments_parallel(
                            chunk_segs,
                            audio_dir,
                            speed=job.voice_speed,
                            max_workers=max(1, min(3, self.settings.max_tts_workers)),
                            on_progress=_on_tts_progress_v2,
                            reuse_existing=True,
                            should_abort=lambda: not self._is_token_current(job_id, token),
                        )
                        apply_chunk_tts_results(scraped_tree, chunk_segs)
                        scraped_tree.save_json(tree_json)
                        enabled_count = len(chunk_segs)
                    else:
                        router.assign_voices(job.segments, job.selected_voices, job.voice_assign_mode)
                        job.ensure_root_first()
                        render_cards_for_job_skia(job.segments, job.layout, out_dir / "styled-cards")

                        def _on_tts_progress(done_n: int, total_n: int) -> None:
                            if not self._is_token_current(job_id, token):
                                return
                            ratio = (done_n / total_n) if total_n > 0 else 1.0
                            job.progress_pct = max(job.progress_pct, round(62.0 + ratio * 18.0, 1))
                            job.status_detail = f"Đang tạo giọng đọc AI ({done_n}/{total_n} đoạn)..."
                            job.update_step("tts", "running", f"{done_n}/{total_n} đoạn")
                            self._emit_job_changed(job_id)

                        total_dur = router.synthesize_segments_parallel(
                            job.segments,
                            audio_dir,
                            speed=job.voice_speed,
                            max_workers=max(1, min(3, self.settings.max_tts_workers)),
                            on_progress=_on_tts_progress,
                            reuse_existing=True,
                            should_abort=lambda: not self._is_token_current(job_id, token),
                        )
                    self._check_abort(job_id, token)
                    tts_summary = f"{enabled_count} đoạn · {total_dur:.1f}s"
                    job.progress_pct = max(job.progress_pct, 81.0)
                    job.status_detail = f"Hoàn tất giọng đọc ({tts_summary})"
                    job.update_step("tts", "done", tts_summary)
                    job.append_log(f"Hoàn tất giọng đọc AI ({tts_summary}).")
                    self._emit_job_changed(job_id, persist=True)

            # =========================================================
            # STAGE 3.5: Compile Declarative Flat Timeline Script (V2)
            # =========================================================
            self._check_abort(job_id, token)
            ensure_web_v2_script_step(job)
            tree_json = out_dir / "thread_tree.json"
            timeline_script_json = out_dir / "timeline_script.json"
            if tree_json.is_file():
                script_already_done = (
                    self._step_status(job, "script") == "done" and timeline_script_json.is_file()
                )
                if not script_already_done:
                    job.progress_pct = max(job.progress_pct, 82.0)
                    job.status_detail = "Đang biên dịch kịch bản timeline (tọa độ & thời lượng)..."
                    job.update_step("script", "running", "Đang tính tọa độ & timeline...")
                    job.append_log("Bắt đầu biên dịch file kịch bản phẳng timeline_script.json...")
                    self._emit_job_changed(job_id)

                    scraped_tree = ScrapedThread.load_json(tree_json)
                    compiled_script = compile_v2_timeline_step(job, scraped_tree, out_dir)
                    script_summary = f"{len(compiled_script.items)} lớp · {compiled_script.total_duration:.1f}s"
                    job.progress_pct = max(job.progress_pct, 84.0)
                    job.status_detail = f"Đã tạo kịch bản ({script_summary})"
                    job.update_step("script", "done", script_summary)
                    job.append_log(f"Hoàn tất kịch bản timeline_script.json ({script_summary}).")
                    self._emit_job_changed(job_id, persist=True)
            else:
                job.update_step("script", "skipped", "Kịch bản thủ công")

            # =========================================================
            # STAGE 4: FFmpeg GPU/CPU Video Composition
            # =========================================================
            self._check_abort(job_id, token)
            job.update_step("render", "waiting", "Chờ luồng FFmpeg...")
            self._emit_job_changed(job_id)

            with self._render_sem:
                self._check_abort(job_id, token)
                job.stage = JobStage.RENDERING.value
                job.progress_pct = max(job.progress_pct, 85.0)
                job.status_detail = "Đang ghép video 1080x1920 & trộn âm thanh..."
                job.update_step("render", "running", "Khởi tạo FFmpeg...")
                bgm_pct = job.media.bgm_volume_pct if job.media.bgm_enabled else 0
                sfx_pct = job.media.sfx_volume_pct if job.media.sfx_enabled else 0
                job.append_log(
                    f"Bắt đầu ghép video 1080x1920 & trộn âm thanh đa kênh (BGM: {bgm_pct}% · SFX: {sfx_pct}%)..."
                )
                self._emit_job_changed(job_id)

                def _on_render_progress(msg: str, pct: float) -> None:
                    if not self._is_token_current(job_id, token):
                        return
                    job.progress_pct = max(job.progress_pct, pct)
                    job.status_detail = msg
                    job.update_step("render", "running", msg)
                    job.append_log(msg)
                    self._emit_job_changed(job_id)

                if timeline_script_json.is_file():
                    final_mp4 = render_v2_timeline_step(
                        job,
                        out_dir,
                        prefer_nvenc=self.settings.prefer_nvenc,
                        on_progress=_on_render_progress,
                        should_abort=lambda: not self._is_token_current(job_id, token),
                        register_proc=lambda proc: self._register_proc(job_id, token, proc),
                    )
                else:
                    final_mp4 = compose_final_video(
                        job,
                        out_dir,
                        prefer_nvenc=self.settings.prefer_nvenc,
                        on_progress=_on_render_progress,
                        should_abort=lambda: not self._is_token_current(job_id, token),
                        register_proc=lambda proc: self._register_proc(job_id, token, proc),
                    )
                self._check_abort(job_id, token)

            job.stage = JobStage.COMPLETED.value
            job.progress_pct = 100.0
            job.status_detail = f"Hoàn tất ({job.total_duration_sec:.1f}s) → {final_mp4.name}"
            job.update_step("render", "done", f"{final_mp4.name} ({job.total_duration_sec:.1f}s)")
            job.append_log(f"Xuất video thành công: {final_mp4.name} ({job.total_duration_sec:.1f}s)")
            logger.info("[Job #%s] Xuất video thành công: %s", job_id, final_mp4)
            self._emit_job_changed(job_id, persist=True)
            self._emit_job_finished(job_id, str(final_mp4))

        except (_JobAbortedSignal, TTSAbortedError, RenderAbortedError):
            # Paused, cancelled, or superseded by a newer resume token — state was already updated cleanly
            return
        except Exception as exc:
            if not self._is_token_current(job_id, token):
                return
            clean_err = format_tts_error(exc)
            logger.error("[Job #%s] Lỗi xử lý: %s", job_id, exc)
            job.stage = JobStage.FAILED.value
            job.error_message = clean_err
            job.status_detail = f"Lỗi: {clean_err}"
            self._mark_active_step(job, "error", clean_err)
            job.append_log(f"Lỗi: {clean_err}")
            self._emit_job_changed(job_id, persist=True)

    def _make_tts_router(self) -> TTSRouter:
        return TTSRouter(
            capcut_device_json=self.settings.capcut_device_json,
            vieneu_endpoint=self.settings.vieneu_endpoint,
            vieneu_clone_ref_audio=self.settings.vieneu_clone_ref_audio,
            vieneu_clone_ref_text=self.settings.vieneu_clone_ref_text,
        )
