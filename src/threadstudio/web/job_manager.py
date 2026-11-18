"""Async publish job queue, persistence, and SSE event broadcasting."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime
import json
from pathlib import Path
import threading
from typing import Any, Callable
import uuid

from ..core.config import project_root
from ..services.channel_store import SocialChannel
from ..services.publisher import (
    ChannelWarning,
    PublishChannelResult,
    PublishRequest,
    build_channel_warning,
    classify_publish_error,
    publish_to_channels,
)


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


@dataclass
class JobChannelState:
    uid: str
    platform: str
    platform_label: str
    display_name: str
    handle: str
    profile_id: str
    provider_id: str
    status: str = "queued"  # queued | running | success | quota_exceeded | error
    detail: str = "Đang chờ xử lý..."
    video_link: str = ""
    error_code: str = ""
    warnings: list[dict[str, str]] = field(default_factory=list)
    cleared_warning_codes: list[str] = field(default_factory=list)

    @classmethod
    def from_channel(cls, ch: SocialChannel) -> JobChannelState:
        return cls(
            uid=ch.uid,
            platform=ch.platform,
            platform_label=ch.platform_label,
            display_name=ch.display_name,
            handle=ch.handle,
            profile_id=ch.profile_id,
            provider_id=ch.provider_id or "camoufox",
        )

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> JobChannelState:
        raw_status = str(raw.get("status", "queued"))
        raw_detail = str(raw.get("detail", ""))
        raw_code = str(raw.get("error_code", ""))
        if raw_status == "error" and not raw_code:
            detected_code, normalized_detail = classify_publish_error(raw_detail)
            if detected_code == "quota_exceeded":
                raw_status = "quota_exceeded"
                raw_code = "quota_exceeded"
                raw_detail = normalized_detail

        raw_warnings_in = raw.get("warnings") or []
        warnings_list: list[dict[str, str]] = [
            ChannelWarning.from_dict(w).to_dict()
            for w in raw_warnings_in
            if isinstance(w, dict)
        ]
        # Upgrade legacy inline "· ⚠ ..." notes from older web_jobs.json records automatically
        if not warnings_list and raw_status == "success" and "· ⚠" in raw_detail:
            base_detail, legacy_note = raw_detail.split("· ⚠", 1)
            raw_detail = base_detail.strip()
            warnings_list.append(build_channel_warning("", legacy_note.strip()).to_dict())

        cleared_codes = [str(c).strip() for c in (raw.get("cleared_warning_codes") or []) if str(c).strip()]
        return cls(
            uid=str(raw.get("uid", "")),
            platform=str(raw.get("platform", "")),
            platform_label=str(raw.get("platform_label", "")),
            display_name=str(raw.get("display_name", "")),
            handle=str(raw.get("handle", "")),
            profile_id=str(raw.get("profile_id", "")),
            provider_id=str(raw.get("provider_id", "camoufox")),
            status=raw_status,
            detail=raw_detail,
            video_link=str(raw.get("video_link", "")),
            error_code=raw_code,
            warnings=warnings_list,
            cleared_warning_codes=cleared_codes,
        )


@dataclass
class PublishJob:
    id: str
    title: str
    description: str
    keywords: list[str]
    visibility: str
    publish_at: str | None
    dry_run: bool
    source_type: str
    source_id: str
    video_name: str
    video_path: str
    preview_url: str
    thumbnail_id: str | None = None
    thumbnail_path: str | None = None
    status: str = "queued"  # queued | running | completed | partial | failed
    created_at: str = field(default_factory=_now_iso)
    started_at: str = ""
    finished_at: str = ""
    channels: list[JobChannelState] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "keywords": list(self.keywords),
            "visibility": self.visibility,
            "publish_at": self.publish_at,
            "dry_run": self.dry_run,
            "source_type": self.source_type,
            "source_id": self.source_id,
            "video_name": self.video_name,
            "preview_url": self.preview_url,
            "thumbnail_id": self.thumbnail_id,
            "status": self.status,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "channels": [asdict(c) for c in self.channels],
            "logs": list(self.logs),
            "error": self.error,
        }

    def to_storage_dict(self) -> dict[str, Any]:
        d = self.to_dict()
        d["video_path"] = self.video_path
        d["thumbnail_path"] = self.thumbnail_path
        return d

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> PublishJob:
        return cls(
            id=str(raw.get("id", "")),
            title=str(raw.get("title", "")),
            description=str(raw.get("description", "")),
            keywords=[str(k) for k in (raw.get("keywords") or [])],
            visibility=str(raw.get("visibility", "PUBLIC")),
            publish_at=raw.get("publish_at") or None,
            dry_run=bool(raw.get("dry_run", False)),
            source_type=str(raw.get("source_type", "upload")),
            source_id=str(raw.get("source_id", "")),
            video_name=str(raw.get("video_name", "")),
            video_path=str(raw.get("video_path", "")),
            preview_url=str(raw.get("preview_url", "")),
            thumbnail_id=raw.get("thumbnail_id") or None,
            thumbnail_path=raw.get("thumbnail_path") or None,
            status=str(raw.get("status", "failed")),
            created_at=str(raw.get("created_at", "")),
            started_at=str(raw.get("started_at", "")),
            finished_at=str(raw.get("finished_at", "")),
            channels=[JobChannelState.from_dict(c) for c in (raw.get("channels") or [])],
            logs=[str(x) for x in (raw.get("logs") or [])],
            error=str(raw.get("error", "")),
        )


PublishRunner = Callable[..., list[PublishChannelResult]]


class JobManager:
    """Thread-safe queue & history manager for web publishing jobs."""

    def __init__(
        self,
        store_path: Path | None = None,
        max_concurrent_jobs: int = 2,
        publish_fn: PublishRunner = publish_to_channels,
        on_job_finished: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.store_path = store_path or (project_root() / "user_data" / "web_jobs.json")
        self._publish_fn = publish_fn
        self._on_job_finished = on_job_finished
        self._lock = threading.Lock()
        self._jobs: dict[str, PublishJob] = {}
        self._order: list[str] = []  # newest first
        self._channels_snapshot: dict[str, dict[str, SocialChannel]] = {}
        self._executor = ThreadPoolExecutor(max_workers=max(1, max_concurrent_jobs), thread_name_prefix="web-pub")
        self._loop: asyncio.AbstractEventLoop | None = None
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._load()

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=False)

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        with self._lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers.discard(q)

    def emit_event(self, event: str, payload: dict[str, Any]) -> None:
        self._emit(event, payload)

    def _emit(self, event: str, payload: dict[str, Any]) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        with self._lock:
            subs = list(self._subscribers)
        msg = {"event": event, "data": payload}
        for q in subs:
            def _put(target_q: asyncio.Queue[dict[str, Any]] = q) -> None:
                if target_q.full():
                    try:
                        target_q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                target_q.put_nowait(msg)

            loop.call_soon_threadsafe(_put)

    def _load(self) -> None:
        if not self.store_path.exists():
            return
        try:
            raw = json.loads(self.store_path.read_text(encoding="utf-8"))
            items = raw.get("jobs", []) if isinstance(raw, dict) else []
            dirty = False
            for item in items[:100]:
                job = PublishJob.from_dict(item)
                if not job.id:
                    continue
                if job.status in ("queued", "running"):
                    job.status = "failed"
                    job.error = "Server đã khởi động lại trước khi job hoàn tất."
                    job.finished_at = _now_iso()
                    for ch in job.channels:
                        if ch.status in ("queued", "running"):
                            ch.status = "error"
                            ch.detail = "Bị gián đoạn do server khởi động lại."
                    dirty = True
                self._jobs[job.id] = job
                self._order.append(job.id)
            if dirty:
                self._save_locked()
        except Exception:
            self._jobs = {}
            self._order = []

    def _save_locked(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        jobs_list = [self._jobs[jid].to_storage_dict() for jid in self._order[:100] if jid in self._jobs]
        payload = {"version": 1, "jobs": jobs_list}
        self.store_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def list_jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self._jobs[jid].to_dict() for jid in self._order if jid in self._jobs]

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return job.to_dict() if job else None

    def has_active_job_for_source(self, source_type: str, source_id: str) -> bool:
        """Return True if any queued or running publish job currently targets this source."""
        clean_type = (source_type or "").strip()
        clean_id = (source_id or "").strip()
        if not clean_type or not clean_id:
            return False
        with self._lock:
            for job in self._jobs.values():
                if (
                    job.status in ("queued", "running")
                    and job.source_type == clean_type
                    and job.source_id == clean_id
                ):
                    return True
        return False

    def submit_job(
        self,
        *,
        channels: list[SocialChannel],
        title: str,
        description: str,
        keywords: list[str],
        visibility: str,
        publish_at: str | None,
        dry_run: bool,
        source_type: str,
        source_id: str,
        video_name: str,
        video_path: str,
        preview_url: str,
        thumbnail_id: str | None = None,
        thumbnail_path: str | None = None,
    ) -> dict[str, Any]:
        job_id = f"job-{datetime.now().strftime('%H%M%S')}-{uuid.uuid4().hex[:6]}"
        job = PublishJob(
            id=job_id,
            title=title.strip() or Path(video_name).stem,
            description=description,
            keywords=list(keywords),
            visibility=visibility,
            publish_at=publish_at or None,
            dry_run=dry_run,
            source_type=source_type,
            source_id=source_id,
            video_name=video_name,
            video_path=video_path,
            preview_url=preview_url,
            thumbnail_id=thumbnail_id,
            thumbnail_path=thumbnail_path,
            channels=[JobChannelState.from_channel(ch) for ch in channels],
            logs=[f"[{_now_iso()}] Đã tạo job {job_id} ({len(channels)} kênh) — đang xếp hàng..."],
        )
        with self._lock:
            self._jobs[job_id] = job
            self._order.insert(0, job_id)
            self._channels_snapshot[job_id] = {ch.uid: ch for ch in channels}
            self._save_locked()
            snapshot = job.to_dict()

        self._emit("job_created", snapshot)
        self._executor.submit(self._run_job, job_id, list(channels))
        return snapshot

    def retry_failed_channels(
        self,
        job_id: str,
        resolve_channels: Callable[[list[str]], list[SocialChannel]],
        resolve_paths: Callable[[PublishJob], tuple[str, str | None]] | None = None,
        *,
        include_quota_exceeded: bool = False,
    ) -> dict[str, Any]:
        with self._lock:
            orig = self._jobs.get(job_id)
            if orig is None:
                raise KeyError("Không tìm thấy job.")
            tech_failed_uids = [c.uid for c in orig.channels if c.status == "error"]
            quota_uids = [c.uid for c in orig.channels if c.status == "quota_exceeded"]
            if include_quota_exceeded or not tech_failed_uids:
                failed_uids = tech_failed_uids + quota_uids if include_quota_exceeded else quota_uids
            else:
                failed_uids = tech_failed_uids
            if not failed_uids:
                raise ValueError("Job này không có kênh nào bị lỗi để đăng lại.")
            snap = self._channels_snapshot.get(job_id, {})

        resolved = resolve_channels(failed_uids)
        if not resolved and snap:
            resolved = [snap[uid] for uid in failed_uids if uid in snap]
        if not resolved:
            raise ValueError("Không tìm thấy thông tin các kênh bị lỗi trong ChannelStore.")

        video_path = orig.video_path
        thumb_path = orig.thumbnail_path
        if resolve_paths is not None and (not video_path or (orig.thumbnail_id and not thumb_path)):
            video_path, thumb_path = resolve_paths(orig)

        return self.submit_job(
            channels=resolved,
            title=orig.title,
            description=orig.description,
            keywords=list(orig.keywords),
            visibility=orig.visibility,
            publish_at=orig.publish_at,
            dry_run=orig.dry_run,
            source_type=orig.source_type,
            source_id=orig.source_id,
            video_name=orig.video_name,
            video_path=video_path,
            preview_url=orig.preview_url,
            thumbnail_id=orig.thumbnail_id,
            thumbnail_path=thumb_path,
        )

    def _append_log(self, job_id: str, message: str) -> None:
        line = f"[{_now_iso()}] {message}"
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            job.logs.append(line)
            if len(job.logs) > 300:
                job.logs = job.logs[-300:]
            self._save_locked()
        self._emit("job_log", {"job_id": job_id, "line": line})

    def _run_job(self, job_id: str, channels: list[SocialChannel]) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            job.status = "running"
            job.started_at = _now_iso()
            for ch in job.channels:
                ch.status = "running"
                ch.detail = "Đang chuẩn bị phiên trình duyệt..."
            job.logs.append(f"[{_now_iso()}] Bắt đầu xử lý {len(channels)} kênh...")
            self._save_locked()
            running_snapshot = job.to_dict()
            req = PublishRequest(
                video_path=job.video_path,
                title=job.title,
                description=job.description,
                keywords=list(job.keywords),
                visibility=job.visibility,
                publish_at=job.publish_at,
                thumbnail_path=job.thumbnail_path,
                dry_run=job.dry_run,
            )

        self._emit("job_updated", running_snapshot)

        try:
            results = self._publish_fn(
                channels,
                req,
                max_workers=2,
                on_log=lambda msg: self._append_log(job_id, msg),
            )
            result_map = {r.channel.uid: r for r in results}

            with self._lock:
                job = self._jobs[job_id]
                ok_count = 0
                err_count = 0
                warn_count = 0
                for ch_state in job.channels:
                    res = result_map.get(ch_state.uid)
                    if res is None:
                        ch_state.status = "error"
                        ch_state.detail = "Không nhận được kết quả từ uploader."
                        err_count += 1
                    elif res.ok:
                        ch_state.status = "success"
                        clean_detail = res.detail
                        if res.warnings and "· ⚠" in clean_detail:
                            clean_detail = clean_detail.split("· ⚠", 1)[0].strip()
                        ch_state.detail = clean_detail
                        ch_state.video_link = res.video_link
                        ch_state.error_code = ""
                        ch_state.warnings = [w.to_dict() for w in res.warnings]
                        ch_state.cleared_warning_codes = list(res.cleared_warning_codes)
                        warn_count += len(ch_state.warnings)
                        ok_count += 1
                    else:
                        code = res.error_code
                        detail = res.detail
                        if not code:
                            code, detail = classify_publish_error(detail)
                        ch_state.error_code = code
                        ch_state.detail = detail
                        ch_state.status = "quota_exceeded" if code == "quota_exceeded" else "error"
                        ch_state.warnings = []
                        ch_state.cleared_warning_codes = []
                        err_count += 1

                if ok_count > 0 and err_count == 0:
                    job.status = "completed"
                elif ok_count > 0 and err_count > 0:
                    job.status = "partial"
                else:
                    job.status = "failed"
                job.finished_at = _now_iso()
                warn_note = f" ({warn_count} cảnh báo)" if warn_count > 0 else ""
                job.logs.append(
                    f"[{_now_iso()}] Hoàn tất job: {ok_count} thành công{warn_note}, {err_count} lỗi."
                )
                self._save_locked()
                final_snapshot = job.to_dict()

            self._emit("job_updated", final_snapshot)
            if self._on_job_finished:
                self._on_job_finished(final_snapshot)
        except Exception as exc:
            with self._lock:
                job = self._jobs[job_id]
                job.status = "failed"
                job.error = str(exc)
                job.finished_at = _now_iso()
                for ch_state in job.channels:
                    if ch_state.status in ("queued", "running"):
                        ch_state.status = "error"
                        ch_state.detail = str(exc)
                job.logs.append(f"[{_now_iso()}] Lỗi nghiêm trọng: {exc}")
                self._save_locked()
                fail_snapshot = job.to_dict()

            self._emit("job_updated", fail_snapshot)
