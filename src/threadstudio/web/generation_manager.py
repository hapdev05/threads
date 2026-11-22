"""Headless Threads-to-Video generation manager, lifecycle controls, and sidecar JSON catalog."""
from __future__ import annotations

import copy
from datetime import datetime
import json
from pathlib import Path
import shutil
import threading
from typing import Any, Callable
import urllib.parse

from ..ai.metadata_generator import (
    GeneratedMetadata,
    build_heuristic_metadata,
    generate_high_ctr_metadata,
    load_segments_for_output_video,
)
from ..assets_gen import ensure_sample_assets
from ..core.config import AppSettings
from ..core.ffmpeg_utils import ensure_ffmpeg_in_path
from ..core.models import (
    STAGE_LABELS_VI,
    CommentMode,
    JobStage,
    LayoutConfig,
    SegmentItem,
    VideoJob,
    ensure_root_first,
)
from .headless_pipeline import ACTIVE_STAGES, HeadlessPipelineManager
from .upload_store import UploadStore
from .v2.pipeline_bridge import ensure_web_v2_script_step

_INTERNAL_DIAGNOSTIC_JSONS = {
    "content.json",
    "content-reviewed.json",
    "translation.json",
    "translation-reviewed.json",
    "selected-media.json",
    "v2-layout.json",
    "timeline.json",
    "thread_tree.json",
    "timeline_script.json",
    "ai-metadata.json",
}


def _serialize_video_job(job: VideoJob, output_root: Path) -> dict[str, Any]:
    rel_mp4 = ""
    if job.output_mp4:
        try:
            rel_mp4 = Path(job.output_mp4).resolve().relative_to(output_root.resolve()).as_posix()
        except Exception:
            rel_mp4 = ""
    ordered_segments = ensure_root_first(job.segments)
    if not job.steps:
        job.init_pipeline_steps()
    return {
        "job_id": job.job_id,
        "source_url": job.source_url,
        "title_slug": job.title_slug,
        "created_at": job.created_at,
        "stage": job.stage,
        "stage_label": STAGE_LABELS_VI.get(job.stage, job.stage),
        "progress_pct": round(job.progress_pct, 1),
        "status_detail": job.status_detail,
        "error_message": job.error_message,
        "require_review": job.require_review,
        "use_offline_normalizer": job.use_offline_normalizer,
        "use_ai_normalizer": job.use_ai_normalizer,
        "generate_high_ctr_metadata": job.generate_high_ctr_metadata,
        "comment_mode": job.comment_mode,
        "max_comments": job.max_comments,
        "voice_speed": job.voice_speed,
        "voice_assign_mode": job.voice_assign_mode,
        "bgm_enabled": bool(job.media.bgm_enabled),
        "bgm_volume_pct": int(job.media.bgm_volume_pct),
        "sfx_enabled": bool(job.media.sfx_enabled),
        "sfx_volume_pct": int(job.media.sfx_volume_pct),
        "total_duration_sec": round(job.total_duration_sec, 1),
        "video_rel_path": rel_mp4,
        "preview_url": f"/api/media/preview?source_type=output&source_id={rel_mp4}" if rel_mp4 else "",
        "generated_title": job.generated_title,
        "generated_description": job.generated_description,
        "generated_keywords": list(job.generated_keywords),
        "steps": [dict(st) for st in job.steps],
        "logs": list(job.logs),
        "segments": [
            {
                "seg_id": s.seg_id,
                "is_root_post": s.is_root_post,
                "username": s.username,
                "raw_text": s.raw_text,
                "spoken_text": s.spoken_text,
                "enabled": s.enabled,
                "likes": s.likes,
                "voice_id": s.voice_id,
            }
            for s in ordered_segments
        ],
    }


def _sidecar_path_for_mp4(mp4_path: Path) -> Path:
    return mp4_path.with_suffix(".json")


def _parse_schedule_dt(raw: str | None) -> datetime | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _is_future_schedule(raw: str | None) -> bool:
    dt = _parse_schedule_dt(raw)
    if dt is None:
        return False
    now = datetime.now(dt.tzinfo) if dt.tzinfo else datetime.now()
    return dt > now


def _reconcile_sidecar_schedule(raw: dict[str, Any]) -> bool:
    """Promote scheduled -> published once scheduled_at has elapsed. Returns True if mutated."""
    if str(raw.get("publish_status") or "") != "scheduled":
        return False
    sched = str(raw.get("scheduled_at") or "").strip()
    if not sched or not _is_future_schedule(sched):
        raw["publish_status"] = "published"
        raw["scheduled_at"] = ""
        return True
    return False


class GenerationManager:
    """Coordinates headless Threads video generation jobs, persistence, and sidecar JSON metadata."""

    def __init__(
        self,
        settings: AppSettings,
        *,
        store_path: Path | None = None,
        emit_event: Callable[[str, dict[str, Any]], None] | None = None,
        pipeline: HeadlessPipelineManager | None = None,
        upload_store: UploadStore | None = None,
    ) -> None:
        self.settings = settings
        self._emit = emit_event or (lambda _ev, _data: None)
        self._lock = threading.Lock()
        self._env_ready = False
        self._upload_store = upload_store

        if store_path is not None:
            resolved_store = store_path
        elif self.settings.output_root:
            resolved_store = Path(self.settings.output_root).resolve().parent / "web_gen_jobs.json"
        else:
            resolved_store = self.settings.user_data_dir() / "web_gen_jobs.json"
        self.store_path = resolved_store

        self._pipeline = pipeline or HeadlessPipelineManager(
            self.settings,
            store_path=self.store_path,
            prepare_env_fn=self._prepare_runtime_env,
            on_job_changed=self._handle_job_changed,
            on_job_finished=self._handle_job_finished,
        )

    def _prepare_runtime_env(self) -> None:
        if not self._env_ready:
            ensure_ffmpeg_in_path()
            ensure_sample_assets()
            self._env_ready = True

    def _ensure_pipeline(self) -> HeadlessPipelineManager:
        self._prepare_runtime_env()
        return self._pipeline

    def _handle_job_changed(self, job: VideoJob) -> None:
        dto = _serialize_video_job(job, self.settings.resolved_output_root())
        self._emit("gen_job_updated", dto)

    def _handle_job_finished(self, job: VideoJob, mp4_path_str: str) -> None:
        mp4_path = Path(mp4_path_str)
        if mp4_path.is_file():
            self.write_sidecar_for_job(job, mp4_path)
        self._emit("generated_videos_updated", {"videos": self.list_generated_videos()})

    def write_sidecar_for_job(self, job: VideoJob, mp4_path: Path) -> Path:
        """Create the sidecar .json file alongside the generated .mp4."""
        output_root = self.settings.resolved_output_root().resolve()
        rel_path = mp4_path.resolve().relative_to(output_root).as_posix()

        ordered_segments = ensure_root_first(job.segments)
        if job.generated_title.strip():
            title = job.generated_title.strip()
            description = job.generated_description.strip()
            keywords = list(job.generated_keywords) or ["shorts", "threads"]
        else:
            heuristic = build_heuristic_metadata(ordered_segments, video_filename=mp4_path.name)
            root_seg = next((s for s in ordered_segments if s.is_root_post), None)
            raw_caption = (root_seg.spoken_text or root_seg.raw_text).strip() if root_seg else ""
            title = (raw_caption[:90] + "...") if len(raw_caption) > 90 else (raw_caption or heuristic.title)
            description = raw_caption or heuristic.description
            keywords = ["shorts", "threads"]

        payload = {
            "version": 1,
            "id": f"vid-{job.job_id}",
            "job_id": job.job_id,
            "title": title,
            "description": description,
            "keywords": keywords,
            "source_url": job.source_url,
            "video_rel_path": rel_path,
            "filename": mp4_path.name,
            "size_bytes": mp4_path.stat().st_size,
            "duration_sec": round(job.total_duration_sec, 1),
            "publish_status": "pending",
            "scheduled_at": "",
            "published_links": [],
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }
        sidecar = _sidecar_path_for_mp4(mp4_path)
        sidecar.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return sidecar

    def refresh_runtime_settings(self) -> None:
        self._pipeline.update_concurrency()

    def enqueue_urls(
        self,
        *,
        urls: list[str],
        comment_mode: str = CommentMode.TOP_LIKES_WITH_AUTHOR.value,
        max_comments: int = 8,
        voice_speed: float = 1.25,
        hide_username: bool = False,
        use_offline_normalizer: bool = True,
        use_ai_normalizer: bool = True,
        generate_high_ctr_metadata: bool = True,
        require_review: bool = False,
        bgm_volume_pct: int | None = None,
        sfx_volume_pct: int | None = None,
        bgm_enabled: bool | None = None,
        sfx_enabled: bool | None = None,
        layout_dict: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        pipeline = self._ensure_pipeline()

        layout = LayoutConfig.from_dict(layout_dict or self.settings.layout.to_dict())
        layout.hide_username = bool(hide_username)
        if layout_dict is None or "sub_fit" not in layout_dict:
            layout.sub_fit = self.settings.layout.sub_fit

        base_media = copy.deepcopy(self.settings.media)
        if bgm_volume_pct is not None:
            clamped_bgm = max(0, min(100, int(bgm_volume_pct)))
            base_media.bgm_volume_pct = clamped_bgm
            base_media.bgm_enabled = (
                (clamped_bgm > 0) if bgm_enabled is None else (bool(bgm_enabled) and clamped_bgm > 0)
            )
        elif bgm_enabled is not None:
            base_media.bgm_enabled = bool(bgm_enabled)

        if sfx_volume_pct is not None:
            clamped_sfx = max(0, min(100, int(sfx_volume_pct)))
            base_media.sfx_volume_pct = clamped_sfx
            base_media.sfx_enabled = (
                (clamped_sfx > 0) if sfx_enabled is None else (bool(sfx_enabled) and clamped_sfx > 0)
            )
        elif sfx_enabled is not None:
            base_media.sfx_enabled = bool(sfx_enabled)

        jobs: list[VideoJob] = []
        for url in urls:
            cleaned = url.strip()
            if not cleaned:
                continue
            job = VideoJob(
                source_url=cleaned,
                require_review=bool(require_review),
                use_offline_normalizer=bool(use_offline_normalizer),
                use_ai_normalizer=bool(use_ai_normalizer),
                generate_high_ctr_metadata=bool(generate_high_ctr_metadata),
                comment_mode=comment_mode,
                max_comments=max(1, min(30, int(max_comments))),
                voice_speed=max(0.7, min(1.8, float(voice_speed))),
                voice_assign_mode=self.settings.voice_assign_mode,
                selected_voices=list(self.settings.selected_voices),
                layout=copy.deepcopy(layout),
                media=copy.deepcopy(base_media),
            )
            job.init_pipeline_steps()
            ensure_web_v2_script_step(job)
            job.append_log(f"Đã thêm vào hàng đợi tạo video: {cleaned}")
            jobs.append(job)

        if not jobs:
            return []

        pipeline.enqueue_jobs(jobs)
        out_root = self.settings.resolved_output_root()
        dtos = [_serialize_video_job(j, out_root) for j in jobs]
        for dto in dtos:
            self._emit("gen_job_created", dto)
        return dtos

    def list_jobs(self) -> list[dict[str, Any]]:
        out_root = self.settings.resolved_output_root()
        return [
            _serialize_video_job(self._pipeline.jobs[jid], out_root)
            for jid in reversed(self._pipeline.job_order)
            if jid in self._pipeline.jobs
        ]

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        job = self._pipeline.jobs.get(job_id)
        if not job:
            return None
        return _serialize_video_job(job, self.settings.resolved_output_root())

    def approve_job(self, job_id: str, edited_segments: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        pipeline = self._ensure_pipeline()
        job = pipeline.jobs.get(job_id)
        if not job:
            raise KeyError("Không tìm thấy job tạo video.")
        if job.stage != JobStage.AWAITING_REVIEW.value:
            raise ValueError("Job không ở trạng thái chờ duyệt.")

        if edited_segments is not None:
            seg_map = {s.seg_id: s for s in job.segments}
            for item in edited_segments:
                sid = str(item.get("seg_id", ""))
                if sid in seg_map:
                    if "spoken_text" in item:
                        seg_map[sid].spoken_text = str(item["spoken_text"])
                    if "enabled" in item:
                        seg_map[sid].enabled = bool(item["enabled"])
        job.ensure_root_first()

        pipeline.approve_and_render(job_id)
        return _serialize_video_job(job, self.settings.resolved_output_root())

    def pause_job(self, job_id: str) -> dict[str, Any]:
        job = self._pipeline.pause_job(job_id)
        return _serialize_video_job(job, self.settings.resolved_output_root())

    def resume_job(self, job_id: str, *, from_scratch: bool = False) -> dict[str, Any]:
        pipeline = self._ensure_pipeline()
        job = pipeline.resume_job(job_id, from_scratch=from_scratch)
        return _serialize_video_job(job, self.settings.resolved_output_root())

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        job = self._pipeline.cancel_job(job_id)
        return _serialize_video_job(job, self.settings.resolved_output_root())

    def delete_job(self, job_id: str) -> bool:
        removed = self._pipeline.delete_job(job_id)
        if not removed:
            raise KeyError("Không tìm thấy job tạo video cần xóa.")
        self._emit("gen_job_deleted", {"job_id": job_id})
        return True

    def batch_action(self, action: str) -> dict[str, Any]:
        clean = (action or "").strip().lower()
        affected = 0

        if clean == "retry_failed":
            pipeline = self._ensure_pipeline()
            target_ids = [
                jid for jid in list(pipeline.job_order)
                if jid in pipeline.jobs and pipeline.jobs[jid].stage == JobStage.FAILED.value
            ]
            for jid in target_ids:
                pipeline.resume_job(jid, from_scratch=False)
                affected += 1

        elif clean == "resume_paused":
            pipeline = self._ensure_pipeline()
            target_ids = [
                jid for jid in list(pipeline.job_order)
                if jid in pipeline.jobs and pipeline.jobs[jid].stage == JobStage.PAUSED.value
            ]
            for jid in target_ids:
                pipeline.resume_job(jid, from_scratch=False)
                affected += 1

        elif clean == "pause_all":
            target_ids = [
                jid for jid in list(self._pipeline.job_order)
                if jid in self._pipeline.jobs
                and (
                    self._pipeline.jobs[jid].stage in ACTIVE_STAGES
                    or self._pipeline.jobs[jid].stage == JobStage.AWAITING_REVIEW.value
                )
            ]
            for jid in target_ids:
                self._pipeline.pause_job(jid)
                affected += 1

        elif clean == "clear_finished":
            removed = self._pipeline.clear_finished_jobs()
            affected = len(removed)
            self._emit("gen_jobs_snapshot", {"gen_jobs": self.list_jobs()})

        else:
            raise ValueError(f"Hành động hàng loạt không hợp lệ: '{action}'.")

        return {
            "ok": True,
            "action": clean,
            "affected": affected,
            "jobs": self.list_jobs(),
        }

    def regenerate_metadata_for_publish(
        self,
        *,
        source_type: str = "",
        source_id: str = "",
        video_filename: str = "",
        current_title: str = "",
        current_description: str = "",
        current_keywords: list[str] | None = None,
        custom_prompt: str = "",
        target_platforms: list[str] | None = None,
    ) -> GeneratedMetadata:
        """Generate or regenerate High-CTR metadata on demand for the Web Publisher form."""
        segments: list[SegmentItem] = []
        mp4_path: Path | None = None

        if source_type == "output" and source_id.strip():
            output_root = self.settings.resolved_output_root().resolve()
            cand = (output_root / source_id.strip()).resolve()
            if not cand.is_relative_to(output_root) or not cand.is_file():
                raise FileNotFoundError("Không tìm thấy video output đã chọn.")
            mp4_path = cand
            segments = load_segments_for_output_video(cand.parent)
            if not video_filename:
                video_filename = cand.name

        meta = generate_high_ctr_metadata(
            segments=segments or None,
            fallback_title=current_title,
            fallback_description=current_description,
            fallback_keywords=current_keywords,
            video_filename=video_filename,
            custom_prompt=custom_prompt,
            target_platforms=target_platforms,
            settings=self.settings,
            require_ai=True,
        )

        # Persist updated metadata back into sidecar JSON if this is a generated output video
        if mp4_path is not None:
            sidecar = _sidecar_path_for_mp4(mp4_path)
            if sidecar.is_file():
                with self._lock:
                    try:
                        raw = json.loads(sidecar.read_text(encoding="utf-8"))
                        if isinstance(raw, dict):
                            raw["title"] = meta.title
                            raw["description"] = meta.description
                            raw["keywords"] = list(meta.keywords)
                            sidecar.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
                    except Exception:
                        pass
                self._emit("generated_videos_updated", {"videos": self.list_generated_videos()})

        return meta

    def _get_upload_store(self) -> UploadStore:
        if self._upload_store is None:
            self._upload_store = UploadStore(output_dir=self.settings.resolved_output_root())
        return self._upload_store

    def _resolve_cover_thumbnail(self, rel: str, raw: dict[str, Any]) -> tuple[str | None, str]:
        """Resolve (selected_thumbnail_id, thumbnail_url) from sidecar override or default Threads post image."""
        store = self._get_upload_store()
        if "selected_thumbnail_id" in raw:
            saved_id = raw.get("selected_thumbnail_id")
            if saved_id == "":
                return "", ""
            if isinstance(saved_id, str) and saved_id.strip():
                clean_id = saved_id.strip()
                try:
                    store.resolve_thumbnail(clean_id)
                    encoded = urllib.parse.quote(clean_id, safe="")
                    return clean_id, f"/api/thumbnails/preview?thumbnail_id={encoded}"
                except Exception:
                    pass

        try:
            thumbs = store.list_threads_thumbnails_for_output(rel)
            if thumbs:
                return str(thumbs[0]["thumbnail_id"]), str(thumbs[0]["preview_url"])
        except Exception:
            pass
        return None, ""

    def list_generated_videos(self, limit: int = 60) -> list[dict[str, Any]]:
        """Scan output/ for generated .mp4 + .json sidecars and return clean UI items."""
        output_root = self.settings.resolved_output_root().resolve()
        if not output_root.exists():
            return []

        items: list[tuple[float, dict[str, Any]]] = []
        for json_path in output_root.rglob("*.json"):
            if json_path.name in _INTERNAL_DIAGNOSTIC_JSONS:
                continue
            mp4_path = json_path.with_suffix(".mp4")
            if not mp4_path.is_file():
                continue
            try:
                raw = json.loads(json_path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict) or "video_rel_path" not in raw:
                    continue
                if str(raw.get("publish_status") or "") == "scheduled":
                    with self._lock:
                        fresh = json.loads(json_path.read_text(encoding="utf-8"))
                        if isinstance(fresh, dict) and _reconcile_sidecar_schedule(fresh):
                            json_path.write_text(json.dumps(fresh, ensure_ascii=False, indent=2), encoding="utf-8")
                            raw = fresh
                        elif isinstance(fresh, dict):
                            raw = fresh
                rel = mp4_path.resolve().relative_to(output_root).as_posix()
                stat = mp4_path.stat()
                selected_thumb_id, thumb_url = self._resolve_cover_thumbnail(rel, raw)
                pub_status = str(raw.get("publish_status") or "pending")
                sched_at = str(raw.get("scheduled_at") or "").strip() if pub_status == "scheduled" else ""
                items.append(
                    (
                        stat.st_mtime,
                        {
                            "id": str(raw.get("id") or mp4_path.stem),
                            "title": str(raw.get("title") or mp4_path.stem),
                            "description": str(raw.get("description") or ""),
                            "keywords": [str(k) for k in (raw.get("keywords") or [])],
                            "source_url": str(raw.get("source_url") or ""),
                            "video_rel_path": rel,
                            "filename": mp4_path.name,
                            "size_bytes": stat.st_size,
                            "duration_sec": float(raw.get("duration_sec") or 0.0),
                            "publish_status": pub_status,
                            "scheduled_at": sched_at,
                            "published_links": [str(u) for u in (raw.get("published_links") or [])],
                            "created_at": str(raw.get("created_at") or ""),
                            "preview_url": f"/api/media/preview?source_type=output&source_id={rel}",
                            "selected_thumbnail_id": selected_thumb_id,
                            "thumbnail_url": thumb_url,
                        },
                    )
                )
            except Exception:
                continue

        items.sort(key=lambda pair: pair[0], reverse=True)
        return [item for _, item in items[:limit]]

    def reconcile_scheduled_videos(self) -> bool:
        """Promote any due scheduled videos to published and broadcast SSE if changed."""
        output_root = self.settings.resolved_output_root().resolve()
        if not output_root.exists():
            return False

        changed = False
        for json_path in output_root.rglob("*.json"):
            if json_path.name in _INTERNAL_DIAGNOSTIC_JSONS:
                continue
            mp4_path = json_path.with_suffix(".mp4")
            if not mp4_path.is_file():
                continue
            try:
                with self._lock:
                    raw = json.loads(json_path.read_text(encoding="utf-8"))
                    if not isinstance(raw, dict) or "video_rel_path" not in raw:
                        continue
                    if _reconcile_sidecar_schedule(raw):
                        json_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
                        changed = True
            except Exception:
                continue

        if changed:
            self._emit("generated_videos_updated", {"videos": self.list_generated_videos()})
        return changed

    def update_sidecar_selected_thumbnail(
        self,
        video_rel_path: str,
        thumbnail_id: str | None,
    ) -> tuple[str | None, str]:
        """Persist chosen thumbnail_id (or '' when explicitly cleared) in the sidecar JSON."""
        output_root = self.settings.resolved_output_root().resolve()
        mp4_path = (output_root / video_rel_path.strip()).resolve()
        if not mp4_path.is_relative_to(output_root) or not mp4_path.is_file():
            raise FileNotFoundError("Không tìm thấy video output.")
        sidecar = _sidecar_path_for_mp4(mp4_path)
        if not sidecar.is_file():
            raise FileNotFoundError("Không tìm thấy file sidecar JSON của video.")

        clean_id = (thumbnail_id or "").strip()
        if clean_id:
            self._get_upload_store().resolve_thumbnail(clean_id)

        rel = mp4_path.relative_to(output_root).as_posix()
        with self._lock:
            raw = json.loads(sidecar.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("Sidecar JSON không hợp lệ.")
            raw["selected_thumbnail_id"] = clean_id
            sidecar.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
            resolved_id, resolved_url = self._resolve_cover_thumbnail(rel, raw)

        self._emit("generated_videos_updated", {"videos": self.list_generated_videos()})
        return resolved_id, resolved_url

    def update_sidecar_publish_status(
        self,
        video_rel_path: str,
        status: str,
        links: list[str] | None = None,
        selected_thumbnail_id: str | None = None,
        scheduled_at: str | None = None,
        restore_on_fail: bool = False,
    ) -> None:
        """Update publish_status, scheduled_at, and selected_thumbnail_id in the sidecar JSON."""
        output_root = self.settings.resolved_output_root().resolve()
        mp4_path = (output_root / video_rel_path).resolve()
        if not mp4_path.is_relative_to(output_root) or not mp4_path.is_file():
            return
        sidecar = _sidecar_path_for_mp4(mp4_path)
        if not sidecar.is_file():
            return
        with self._lock:
            try:
                raw = json.loads(sidecar.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    return

                prev_status = str(raw.get("publish_status") or "pending")
                prev_sched = str(raw.get("scheduled_at") or "").strip()

                if status == "publishing":
                    if prev_status != "publishing":
                        raw["_pre_publish_status"] = prev_status
                        raw["_pre_scheduled_at"] = prev_sched
                    raw["publish_status"] = "publishing"
                elif restore_on_fail:
                    restored = str(raw.pop("_pre_publish_status", None) or "pending")
                    restored_sched = str(raw.pop("_pre_scheduled_at", None) or "")
                    if restored == "publishing":
                        restored = "pending"
                    raw["publish_status"] = restored
                    raw["scheduled_at"] = restored_sched if restored == "scheduled" else ""
                    _reconcile_sidecar_schedule(raw)
                else:
                    saved_pre = str(raw.pop("_pre_publish_status", None) or "")
                    raw.pop("_pre_scheduled_at", None)
                    if status == "scheduled":
                        sched_str = (scheduled_at or "").strip()
                        if saved_pre == "published" or not _is_future_schedule(sched_str):
                            raw["publish_status"] = "published"
                            raw["scheduled_at"] = ""
                        else:
                            raw["publish_status"] = "scheduled"
                            raw["scheduled_at"] = sched_str
                    elif status == "published":
                        raw["publish_status"] = "published"
                        raw["scheduled_at"] = ""
                    else:
                        raw["publish_status"] = status
                        raw["scheduled_at"] = ""

                if selected_thumbnail_id is not None:
                    raw["selected_thumbnail_id"] = selected_thumbnail_id.strip()
                if links:
                    existing = list(raw.get("published_links") or [])
                    for lnk in links:
                        if lnk and lnk not in existing:
                            existing.append(lnk)
                    raw["published_links"] = existing
                sidecar.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                return
        self._emit("generated_videos_updated", {"videos": self.list_generated_videos()})

    def delete_generated_video(self, video_rel_path: str) -> dict[str, Any]:
        """Safely delete a generated video, its project directory (1st-level under output/), and queue job."""
        clean_rel = (video_rel_path or "").strip()
        if not clean_rel:
            raise ValueError("Thiếu đường dẫn video cần xóa.")

        output_root = self.settings.resolved_output_root().resolve()
        mp4_path = (output_root / clean_rel).resolve()
        if not mp4_path.is_relative_to(output_root) or mp4_path == output_root:
            raise FileNotFoundError("Đường dẫn video không hợp lệ.")

        sidecar = _sidecar_path_for_mp4(mp4_path)
        if not mp4_path.is_file() and not sidecar.is_file():
            raise FileNotFoundError("Không tìm thấy video hoặc file dự án cần xóa.")

        rel = mp4_path.relative_to(output_root).as_posix()
        job_id = ""
        if sidecar.is_file():
            try:
                raw = json.loads(sidecar.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    job_id = str(raw.get("job_id") or "").strip()
            except Exception:
                pass

        # Locate matching pipeline job even if sidecar lacked job_id
        if not job_id:
            for jid, j in list(self._pipeline.jobs.items()):
                if j.output_mp4:
                    try:
                        if Path(j.output_mp4).resolve() == mp4_path:
                            job_id = jid
                            break
                    except Exception:
                        continue

        if job_id and job_id in self._pipeline.jobs:
            job_obj = self._pipeline.jobs[job_id]
            if job_obj.stage in ACTIVE_STAGES:
                raise RuntimeError("Video này đang trong quá trình tạo, hãy tạm dừng hoặc hủy job trước khi xóa.")

        project_dir = mp4_path.parent.resolve()
        deleted_project_dir = ""
        with self._lock:
            if project_dir != output_root and project_dir.parent == output_root and project_dir.is_dir():
                shutil.rmtree(project_dir)
                deleted_project_dir = project_dir.name
            else:
                mp4_path.unlink(missing_ok=True)
                sidecar.unlink(missing_ok=True)

        deleted_job_id = ""
        if job_id and self._pipeline.delete_job(job_id):
            deleted_job_id = job_id
            self._emit("gen_job_deleted", {"job_id": job_id})

        self._emit("generated_videos_updated", {"videos": self.list_generated_videos()})
        return {
            "ok": True,
            "video_rel_path": rel,
            "deleted_project_dir": deleted_project_dir,
            "deleted_job_id": deleted_job_id,
        }
