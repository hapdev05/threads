"""Headless Threads-to-Video generation manager, lifecycle controls, and sidecar JSON catalog."""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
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

_INTERNAL_DIAGNOSTIC_JSONS = {
    "content.json",
    "content-reviewed.json",
    "translation.json",
    "translation-reviewed.json",
    "selected-media.json",
    "v2-layout.json",
    "timeline.json",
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
            "published_links": [],
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }
        sidecar = _sidecar_path_for_mp4(mp4_path)
        sidecar.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return sidecar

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
        layout_dict: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        pipeline = self._ensure_pipeline()

        layout = LayoutConfig.from_dict(layout_dict or self.settings.layout.to_dict())
        layout.hide_username = bool(hide_username)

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
                layout=layout,
                media=self.settings.media,
            )
            job.init_pipeline_steps()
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
                rel = mp4_path.resolve().relative_to(output_root).as_posix()
                stat = mp4_path.stat()
                selected_thumb_id, thumb_url = self._resolve_cover_thumbnail(rel, raw)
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
                            "publish_status": str(raw.get("publish_status") or "pending"),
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
    ) -> None:
        """Update publish_status (and optionally selected_thumbnail_id) in the sidecar JSON."""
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
                raw["publish_status"] = status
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
