"""Standalone aiohttp web server for the React/TypeScript Web Publisher Portal."""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timedelta
import json
import logging
from pathlib import Path
import threading
import webbrowser

from aiohttp import web

from ..ai.gemini_client import GeminiClientError, has_gemini_api_key
from ..core.config import AppSettings, project_root
from ..services.browser_provider import (
    get_provider,
    list_providers,
    load_dotenv_if_present,
    register_provider,
    resolve_browser_headless,
)
from ..services.camoufox_provider import CamoufoxProvider
from ..services.channel_store import PLATFORM_LABELS, ChannelStore, SocialChannel, now_iso
from ..services.donut_client import DonutPlanRequiredError
from ..services.donut_provider import DonutProvider
from ..services.threads_service import ThreadsService
from ..services.tts_service import TTSService
from .account_manager import AccountManager
from .api_v1 import api_v1_error_middleware, register_api_v1_routes
from .generation_manager import GenerationManager
from .job_manager import JobManager
from .settings_service import SettingsService
from .upload_store import UploadStore

logger = logging.getLogger("threadstudio.web")

SUPPORTED_PLATFORMS = {"youtube", "tiktok"}


def _is_channel_quota_exhausted(ch: SocialChannel) -> tuple[bool, str]:
    """Return (is_exhausted_within_24h, exhausted_at_iso)."""
    ts = str((ch.extra or {}).get("quota_exhausted_at") or "").strip()
    if not ts:
        return False, ""
    try:
        dt = datetime.fromisoformat(ts)
        now = datetime.now(dt.tzinfo) if dt.tzinfo else datetime.now()
        if now - dt < timedelta(hours=24):
            return True, ts
    except Exception:
        pass
    return False, ""


def _extract_channel_warnings(ch: SocialChannel) -> list[dict[str, str]]:
    """Return normalized persistent channel-scoped warnings stored in `ch.extra['warnings']`."""
    raw = (ch.extra or {}).get("warnings")
    if not isinstance(raw, list):
        return []
    out: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        code = str(item.get("code") or "").strip()
        badge = str(item.get("badge") or "").strip()
        message = str(item.get("message") or "").strip()
        if not code or not (badge or message):
            continue
        out.append(
            {
                "code": code,
                "badge": badge or "Cảnh báo",
                "message": message,
                "scope": "channel",
                "updated_at": str(item.get("updated_at") or ""),
            }
        )
    return out


class _LiveChannelStore:
    """Thread-safe wrapper around ChannelStore that auto-reloads when channels.json changes."""

    def __init__(self, store: ChannelStore) -> None:
        self._store = store
        self._lock = threading.Lock()
        self._last_mtime: float = self._read_mtime()

    def _read_mtime(self) -> float:
        try:
            return self._store.path.stat().st_mtime if self._store.path.exists() else 0.0
        except OSError:
            return 0.0

    def list_channels(self) -> list[SocialChannel]:
        with self._lock:
            mtime = self._read_mtime()
            if mtime != self._last_mtime:
                self._store.load()
                self._last_mtime = mtime
            return self._store.list_channels()

    def resolve_uids(self, uids: list[str]) -> list[SocialChannel]:
        channels = {c.uid: c for c in self.list_channels()}
        return [channels[u] for u in uids if u in channels]

    def _reload_if_needed_locked(self) -> None:
        mtime = self._read_mtime()
        if mtime != self._last_mtime:
            self._store.load()
            self._last_mtime = mtime

    def upsert_manual(self, channel: SocialChannel) -> SocialChannel:
        with self._lock:
            self._reload_if_needed_locked()
            existing = self._store._channels.get(channel.uid)
            if existing is not None:
                if not channel.avatar_url and existing.avatar_url:
                    channel.avatar_url = existing.avatar_url
                merged_extra = dict(existing.extra)
                merged_extra.update(channel.extra)
                channel.extra = merged_extra
            saved = self._store.upsert(channel)
            self._last_mtime = self._read_mtime()
            return saved

    def upsert_scanned(self, channels: list[SocialChannel]) -> int:
        """Upsert scanned channels while preserving quota, warnings, and user-managed settings."""
        if not channels:
            return 0
        with self._lock:
            self._reload_if_needed_locked()
            for ch in channels:
                existing = self._store._channels.get(ch.uid)
                if existing is not None:
                    if "quota_exhausted_at" in existing.extra and "quota_exhausted_at" not in ch.extra:
                        ch.extra["quota_exhausted_at"] = existing.extra["quota_exhausted_at"]
                    if "warnings" in existing.extra and "warnings" not in ch.extra:
                        ch.extra["warnings"] = list(existing.extra["warnings"])
                    if "custom_hashtags" in existing.extra and "custom_hashtags" not in ch.extra:
                        ch.extra["custom_hashtags"] = list(existing.extra["custom_hashtags"])
                    if "posting_schedule" in existing.extra and "posting_schedule" not in ch.extra:
                        ch.extra["posting_schedule"] = list(existing.extra["posting_schedule"])
                    if "topic_description" in existing.extra and "topic_description" not in ch.extra:
                        ch.extra["topic_description"] = str(existing.extra["topic_description"])
            count = self._store.upsert_many(channels)
            self._last_mtime = self._read_mtime()
            return count

    def update_channel_settings(
        self,
        uid: str,
        *,
        display_name: str | None = None,
        handle: str | None = None,
        custom_hashtags: list[str] | None = None,
        posting_schedule: list[str] | None = None,
        topic_description: str | None = None,
    ) -> SocialChannel | None:
        with self._lock:
            self._reload_if_needed_locked()
            ch = self._store._channels.get(uid)
            if ch is None:
                return None
            if display_name is not None:
                clean_name = display_name.strip()
                if not clean_name:
                    raise ValueError("Tên kênh không được để trống.")
                ch.display_name = clean_name
            if handle is not None:
                clean_handle = handle.strip()
                if (
                    clean_handle
                    and not clean_handle.startswith("@")
                    and ch.platform in ("youtube", "tiktok", "threads", "instagram")
                ):
                    clean_handle = f"@{clean_handle}"
                ch.handle = clean_handle
            if custom_hashtags is not None:
                ch.extra["custom_hashtags"] = list(custom_hashtags)
            if posting_schedule is not None:
                ch.extra["posting_schedule"] = list(posting_schedule)
            if topic_description is not None:
                ch.extra["topic_description"] = topic_description.strip()
            saved = self._store.upsert(ch)
            self._last_mtime = self._read_mtime()
            return saved

    def remove(self, uid: str) -> bool:
        with self._lock:
            self._reload_if_needed_locked()
            removed = self._store.remove(uid)
            if removed:
                self._last_mtime = self._read_mtime()
            return removed

    def remove_many(self, uids: list[str]) -> int:
        targets = {u.strip() for u in uids if u and u.strip()}
        if not targets:
            return 0
        with self._lock:
            self._reload_if_needed_locked()
            removed = 0
            for uid in targets:
                if uid in self._store._channels:
                    del self._store._channels[uid]
                    removed += 1
            if removed > 0:
                self._store.save()
                self._last_mtime = self._read_mtime()
            return removed

    def remove_by_profile(self, provider_id: str, profile_id: str) -> int:
        clean_pid = profile_id.strip()
        clean_prov = provider_id.strip().lower()
        if not clean_pid:
            return 0
        with self._lock:
            self._reload_if_needed_locked()
            to_delete = [
                uid
                for uid, ch in self._store._channels.items()
                if ch.profile_id == clean_pid
                and (not clean_prov or (ch.provider_id or "camoufox").lower() == clean_prov)
            ]
            for uid in to_delete:
                del self._store._channels[uid]
            if to_delete:
                self._store.save()
                self._last_mtime = self._read_mtime()
            return len(to_delete)

    def clear_quota(self, uid: str) -> SocialChannel | None:
        with self._lock:
            self._reload_if_needed_locked()
            ch = self._store._channels.get(uid)
            if ch is None:
                return None
            if "quota_exhausted_at" in ch.extra:
                ch.extra.pop("quota_exhausted_at", None)
                self._store.save()
                self._last_mtime = self._read_mtime()
            return ch

    def clear_warning(self, uid: str, code: str | None = None) -> SocialChannel | None:
        """Manually dismiss a specific persistent warning code (or all warnings when `code` is empty)."""
        clean_code = (code or "").strip()
        with self._lock:
            self._reload_if_needed_locked()
            ch = self._store._channels.get(uid)
            if ch is None:
                return None
            existing = _extract_channel_warnings(ch)
            if not existing:
                return ch
            if clean_code:
                remaining = [w for w in existing if w["code"] != clean_code]
            else:
                remaining = []
            if len(remaining) != len(existing):
                if remaining:
                    ch.extra["warnings"] = remaining
                else:
                    ch.extra.pop("warnings", None)
                self._store.save()
                self._last_mtime = self._read_mtime()
            return ch

    def sync_channel_warnings(self, job_channels: list[dict]) -> bool:
        """Persist `scope='channel'` warnings and auto-clear resolved `cleared_warning_codes`."""
        if not job_channels:
            return False
        with self._lock:
            self._reload_if_needed_locked()
            by_uid = {c.uid: c for c in self._store.list_channels()}
            changed = False
            stamp = now_iso()
            for c_dict in job_channels:
                uid = str(c_dict.get("uid") or "").strip()
                ch = by_uid.get(uid)
                if ch is None:
                    continue
                current = {w["code"]: w for w in _extract_channel_warnings(ch)}
                before_snapshot = json.dumps(current, sort_keys=True, ensure_ascii=False)

                for cleared_code in (c_dict.get("cleared_warning_codes") or []):
                    cc = str(cleared_code or "").strip()
                    if cc and cc in current:
                        current.pop(cc, None)

                for raw_w in (c_dict.get("warnings") or []):
                    if not isinstance(raw_w, dict) or str(raw_w.get("scope")) != "channel":
                        continue
                    w_code = str(raw_w.get("code") or "").strip()
                    if not w_code:
                        continue
                    current[w_code] = {
                        "code": w_code,
                        "badge": str(raw_w.get("badge") or "Cảnh báo").strip(),
                        "message": str(raw_w.get("message") or "").strip(),
                        "scope": "channel",
                        "updated_at": stamp,
                    }

                after_snapshot = json.dumps(current, sort_keys=True, ensure_ascii=False)
                if after_snapshot != before_snapshot:
                    if current:
                        ch.extra["warnings"] = list(current.values())
                    else:
                        ch.extra.pop("warnings", None)
                    changed = True

            if changed:
                self._store.save()
                self._last_mtime = self._read_mtime()
            return changed

    def sync_quota_state(self, quota_uids: list[str], success_uids: list[str]) -> bool:
        """Persist or clear 24h quota_exhausted_at timestamps on affected channels."""
        if not quota_uids and not success_uids:
            return False
        with self._lock:
            self._reload_if_needed_locked()
            by_uid = {c.uid: c for c in self._store.list_channels()}
            changed = False
            stamp = now_iso()
            for uid in quota_uids:
                ch = by_uid.get(uid)
                if ch is not None:
                    ch.extra["quota_exhausted_at"] = stamp
                    changed = True
            for uid in success_uids:
                ch = by_uid.get(uid)
                if ch is not None and "quota_exhausted_at" in ch.extra:
                    ch.extra.pop("quota_exhausted_at", None)
                    changed = True
            if changed:
                self._store.save()
                self._last_mtime = self._read_mtime()
            return changed


def _ensure_providers(settings: AppSettings) -> None:
    if get_provider("camoufox") is None:
        register_provider(CamoufoxProvider())
    if get_provider("donut") is None:
        register_provider(DonutProvider(settings))


@web.middleware
async def _cors_middleware(request: web.Request, handler):
    if request.method == "OPTIONS":
        resp = web.Response(status=204)
    else:
        resp = await handler(request)
    origin = request.headers.get("Origin", "")
    if origin.startswith(("http://127.0.0.1:", "http://localhost:")):
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return resp


def create_app(
    *,
    settings: AppSettings | None = None,
    settings_path: Path | None = None,
    channel_store: ChannelStore | None = None,
    upload_store: UploadStore | None = None,
    job_manager: JobManager | None = None,
    generation_manager: GenerationManager | None = None,
    account_manager: AccountManager | None = None,
    threads_service: ThreadsService | None = None,
    tts_service: TTSService | None = None,
    dist_dir: Path | None = None,
    register_default_providers: bool = True,
) -> web.Application:
    cfg = settings or AppSettings.load(settings_path)
    if register_default_providers:
        _ensure_providers(cfg)

    live_channels = _LiveChannelStore(channel_store or ChannelStore())
    uploads = upload_store or UploadStore(output_dir=cfg.resolved_output_root())
    jobs = job_manager or JobManager()
    gen_mgr = generation_manager or GenerationManager(
        cfg,
        emit_event=jobs.emit_event,
        upload_store=uploads,
    )
    if getattr(gen_mgr, "_upload_store", None) is None:
        gen_mgr._upload_store = uploads

    threads_svc = threads_service or ThreadsService(
        max_concurrent_scrapes=cfg.max_scrape_workers,
    )
    tts_svc = tts_service or TTSService(cfg)

    def _on_studio_settings_updated(updated_cfg: AppSettings) -> None:
        uploads.output_dir = updated_cfg.resolved_output_root().resolve()
        gen_mgr.refresh_runtime_settings()
        tts_svc.refresh_settings()
        jobs.emit_event("generated_videos_updated", {"videos": gen_mgr.list_generated_videos()})

    studio_settings = SettingsService(
        cfg,
        settings_path=settings_path,
        on_updated=_on_studio_settings_updated,
    )

    def _serialize_channel(ch: SocialChannel) -> dict:
        d = ch.to_dict()
        d["platform_label"] = PLATFORM_LABELS.get(ch.platform, ch.platform.capitalize())
        d["supported"] = ch.platform in SUPPORTED_PLATFORMS
        exhausted, exhausted_at = _is_channel_quota_exhausted(ch)
        d["quota_exhausted"] = exhausted
        d["quota_exhausted_at"] = exhausted_at
        d["warnings"] = _extract_channel_warnings(ch)
        d["custom_hashtags"] = [
            str(t).strip().lstrip("#")
            for t in (ch.extra.get("custom_hashtags") or [])
            if str(t).strip().lstrip("#")
        ]
        d["posting_schedule"] = [
            str(t).strip()
            for t in (ch.extra.get("posting_schedule") or [])
            if str(t).strip()
        ]
        d["topic_description"] = str(ch.extra.get("topic_description") or "")
        return d

    def _build_channels_payload() -> list[dict]:
        return [_serialize_channel(ch) for ch in live_channels.list_channels()]

    def _on_scanned_channels(discovered: list[SocialChannel]) -> None:
        if discovered:
            live_channels.upsert_scanned(discovered)
            jobs.emit_event("channels_updated", {"channels": _build_channels_payload()})

    if account_manager is not None:
        acct_mgr = account_manager
        acct_mgr.bind_callbacks(on_channels_discovered=_on_scanned_channels, emit_event=jobs.emit_event)
    else:
        acct_mgr = AccountManager(
            cfg,
            on_channels_discovered=_on_scanned_channels,
            emit_event=jobs.emit_event,
        )

    def _sync_sidecar_on_publish_finish(job_dict: dict) -> None:
        channels = job_dict.get("channels") or []
        quota_uids = [str(c.get("uid")) for c in channels if c.get("status") == "quota_exceeded" and c.get("uid")]
        success_uids = [str(c.get("uid")) for c in channels if c.get("status") == "success" and c.get("uid")]
        quota_changed = live_channels.sync_quota_state(quota_uids, success_uids)
        warn_changed = live_channels.sync_channel_warnings(channels)
        if quota_changed or warn_changed:
            jobs.emit_event("channels_updated", {"channels": _build_channels_payload()})

        if job_dict.get("source_type") != "output":
            return
        source_id = str(job_dict.get("source_id") or "")
        if not source_id:
            return
        links = [str(c.get("video_link")) for c in channels if c.get("video_link")]
        any_ok = any(c.get("status") == "success" for c in channels)
        publish_at = str(job_dict.get("publish_at") or "").strip() or None
        if any_ok:
            gen_mgr.update_sidecar_publish_status(
                source_id,
                "scheduled" if publish_at else "published",
                links=links,
                scheduled_at=publish_at,
            )
        else:
            gen_mgr.update_sidecar_publish_status(
                source_id,
                "pending",
                links=links,
                restore_on_fail=True,
            )

    if jobs._on_job_finished is None:
        jobs._on_job_finished = _sync_sidecar_on_publish_finish

    frontend_dist = (dist_dir or (project_root() / "web" / "dist")).resolve()

    app = web.Application(
        client_max_size=1024 * 1024 * 1024,  # 1 GB max upload
        middlewares=[_cors_middleware, api_v1_error_middleware],
    )

    reconcile_task: asyncio.Task[None] | None = None

    async def _schedule_reconcile_loop() -> None:
        try:
            while True:
                await asyncio.sleep(15.0)
                await asyncio.to_thread(gen_mgr.reconcile_scheduled_videos)
        except asyncio.CancelledError:
            pass

    async def on_startup(_app: web.Application) -> None:
        nonlocal reconcile_task
        jobs.bind_loop(asyncio.get_running_loop())
        reconcile_task = asyncio.create_task(_schedule_reconcile_loop())

    async def on_cleanup(_app: web.Application) -> None:
        if reconcile_task is not None and not reconcile_task.done():
            reconcile_task.cancel()
            try:
                await reconcile_task
            except asyncio.CancelledError:
                pass
        jobs.shutdown()
        acct_mgr.shutdown()

    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)

    # --- API Handlers ---
    async def handle_health(_request: web.Request) -> web.Response:
        provs = [
            {"id": p.provider_id, "name": p.display_name}
            for p in list_providers()
        ]
        return web.json_response(
            {
                "ok": True,
                "service": "threads-studio-web-publisher",
                "providers": provs,
                "supported_platforms": sorted(SUPPORTED_PLATFORMS),
                "browser_headless": resolve_browser_headless(default=False),
                "ai_configured": has_gemini_api_key(cfg),
            }
        )

    async def handle_channels(_request: web.Request) -> web.Response:
        return web.json_response(
            {
                "channels": _build_channels_payload(),
                "supported_platforms": sorted(SUPPORTED_PLATFORMS),
            }
        )

    async def handle_outputs(_request: web.Request) -> web.Response:
        files = [v.to_dict() for v in uploads.list_output_videos()]
        return web.json_response({"files": files})

    async def handle_output_thumbnails(request: web.Request) -> web.Response:
        source_id = request.query.get("source_id", "").strip()
        if not source_id:
            return web.json_response({"error": "Thiếu tham số source_id."}, status=400)
        try:
            items = uploads.list_threads_thumbnails_for_output(source_id)
        except (FileNotFoundError, ValueError) as exc:
            return web.json_response({"error": str(exc)}, status=404)
        return web.json_response({"thumbnails": items})

    async def handle_upload(request: web.Request) -> web.Response:
        reader = await request.multipart()
        field = await reader.next()
        while field is not None and field.name != "file":
            field = await reader.next()
        if field is None:
            return web.json_response({"error": "Thiếu trường 'file' trong multipart form."}, status=400)

        filename = field.filename or "video.mp4"
        try:
            upload_id, target_path, safe_name = uploads.allocate_upload_target(filename)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

        size_bytes = 0
        try:
            with target_path.open("wb") as fh:
                while True:
                    chunk = await field.read_chunk(1024 * 1024)
                    if not chunk:
                        break
                    fh.write(chunk)
                    size_bytes += len(chunk)
        except Exception as exc:
            target_path.unlink(missing_ok=True)
            return web.json_response({"error": f"Lỗi khi lưu file: {exc}"}, status=500)

        if size_bytes == 0:
            target_path.unlink(missing_ok=True)
            return web.json_response({"error": "File video rỗng (0 bytes)."}, status=400)

        stored = uploads.resolve_source("upload", upload_id)
        return web.json_response(
            {
                "upload_id": upload_id,
                "filename": safe_name,
                "size_bytes": size_bytes,
                "video": stored.to_dict(),
            },
            status=201,
        )

    async def handle_preview(request: web.Request) -> web.StreamResponse:
        source_type = request.query.get("source_type", "")
        source_id = request.query.get("source_id", "")
        try:
            stored = uploads.resolve_source(source_type, source_id)
        except (FileNotFoundError, ValueError) as exc:
            return web.json_response({"error": str(exc)}, status=404)
        return web.FileResponse(path=stored.path)

    async def handle_thumbnail_upload(request: web.Request) -> web.Response:
        reader = await request.multipart()
        field = await reader.next()
        while field is not None and field.name != "file":
            field = await reader.next()
        if field is None:
            return web.json_response({"error": "Thiếu trường 'file' trong multipart form."}, status=400)

        filename = field.filename or "thumbnail.png"
        try:
            thumb_id, target_path, safe_name = uploads.allocate_thumbnail_target(filename)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

        size_bytes = 0
        max_thumb_bytes = 25 * 1024 * 1024  # 25 MB
        try:
            with target_path.open("wb") as fh:
                while True:
                    chunk = await field.read_chunk(256 * 1024)
                    if not chunk:
                        break
                    size_bytes += len(chunk)
                    if size_bytes > max_thumb_bytes:
                        raise ValueError("Ảnh thumbnail vượt quá 25 MB.")
                    fh.write(chunk)
        except ValueError as exc:
            target_path.unlink(missing_ok=True)
            return web.json_response({"error": str(exc)}, status=400)
        except Exception as exc:
            target_path.unlink(missing_ok=True)
            return web.json_response({"error": f"Lỗi khi lưu thumbnail: {exc}"}, status=500)

        if size_bytes == 0:
            target_path.unlink(missing_ok=True)
            return web.json_response({"error": "File thumbnail rỗng (0 bytes)."}, status=400)

        return web.json_response(
            {
                "thumbnail": {
                    "thumbnail_id": thumb_id,
                    "filename": safe_name,
                    "size_bytes": size_bytes,
                    "preview_url": f"/api/thumbnails/preview?thumbnail_id={thumb_id}",
                }
            },
            status=201,
        )

    async def handle_thumbnail_preview(request: web.Request) -> web.StreamResponse:
        thumb_id = request.query.get("thumbnail_id", "")
        try:
            path = uploads.resolve_thumbnail(thumb_id)
        except FileNotFoundError as exc:
            return web.json_response({"error": str(exc)}, status=404)
        return web.FileResponse(path=path)

    async def handle_list_jobs(_request: web.Request) -> web.Response:
        return web.json_response({"jobs": jobs.list_jobs()})

    async def handle_get_job(request: web.Request) -> web.Response:
        job_id = request.match_info["job_id"]
        job = jobs.get_job(job_id)
        if job is None:
            return web.json_response({"error": "Không tìm thấy job."}, status=404)
        return web.json_response({"job": job})

    async def handle_publish(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "JSON body không hợp lệ."}, status=400)

        source_type = str(body.get("source_type", "")).strip()
        source_id = str(body.get("source_id", "")).strip()
        channel_uids = [str(u).strip() for u in (body.get("channel_uids") or []) if str(u).strip()]
        title = str(body.get("title", "")).strip()
        description = str(body.get("description", ""))
        raw_keywords = body.get("keywords") or []
        keywords: list[str] = []
        for item in raw_keywords:
            for part in str(item).split(","):
                cleaned = part.strip().lstrip("#").strip()
                if cleaned and cleaned not in keywords:
                    keywords.append(cleaned)
        visibility = str(body.get("visibility", "PUBLIC")).upper()
        if visibility not in ("PUBLIC", "PRIVATE", "UNLISTED"):
            visibility = "PUBLIC"
        publish_at = str(body.get("publish_at") or "").strip() or None
        thumbnail_id = str(body.get("thumbnail_id") or "").strip() or None
        dry_run = bool(body.get("dry_run", False))

        if not channel_uids:
            return web.json_response({"error": "Vui lòng chọn ít nhất 1 kênh để đăng."}, status=400)

        try:
            stored = uploads.resolve_source(source_type, source_id)
        except (FileNotFoundError, ValueError) as exc:
            return web.json_response({"error": str(exc)}, status=400)

        thumbnail_path: str | None = None
        if thumbnail_id:
            try:
                thumbnail_path = str(uploads.resolve_thumbnail(thumbnail_id, for_publish=True))
            except FileNotFoundError as exc:
                return web.json_response({"error": str(exc)}, status=400)

        selected_channels = live_channels.resolve_uids(channel_uids)
        if not selected_channels:
            return web.json_response({"error": "Không tìm thấy các kênh đã chọn trong ChannelStore."}, status=400)

        if publish_at:
            try:
                parsed_dt = datetime.fromisoformat(publish_at)
            except ValueError:
                return web.json_response({"error": "Định dạng thời gian hẹn đăng không hợp lệ."}, status=400)
            if parsed_dt.tzinfo is None:
                parsed_dt = parsed_dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
            now_dt = datetime.now(parsed_dt.tzinfo)
            if parsed_dt <= now_dt:
                return web.json_response({"error": "Thời gian hẹn đăng phải ở tương lai."}, status=400)
            has_tiktok = any(ch.platform == "tiktok" for ch in selected_channels)
            if has_tiktok:
                if parsed_dt < now_dt + timedelta(minutes=15):
                    return web.json_response(
                        {"error": "TikTok yêu cầu hẹn đăng sau hiện tại ít nhất 15 phút."},
                        status=400,
                    )
                if parsed_dt > now_dt + timedelta(days=10):
                    return web.json_response(
                        {"error": "TikTok chỉ hỗ trợ hẹn đăng tối đa 10 ngày tới."},
                        status=400,
                    )
            else:
                if parsed_dt < now_dt + timedelta(minutes=5):
                    return web.json_response(
                        {"error": "Thời gian hẹn đăng cần sau hiện tại ít nhất 5 phút."},
                        status=400,
                    )
                if parsed_dt > now_dt + timedelta(days=365):
                    return web.json_response(
                        {"error": "Thời gian hẹn đăng không được vượt quá 365 ngày tới."},
                        status=400,
                    )

        job = jobs.submit_job(
            channels=selected_channels,
            title=title or stored.filename,
            description=description,
            keywords=keywords,
            visibility=visibility,
            publish_at=publish_at,
            dry_run=dry_run,
            source_type=stored.source_type,
            source_id=stored.source_id,
            video_name=stored.filename,
            video_path=str(stored.path),
            preview_url=stored.to_dict()["preview_url"],
            thumbnail_id=thumbnail_id,
            thumbnail_path=thumbnail_path,
        )
        if stored.source_type == "output":
            sidecar_thumb = (thumbnail_id or "") if "thumbnail_id" in body else None
            gen_mgr.update_sidecar_publish_status(
                stored.source_id,
                "publishing",
                selected_thumbnail_id=sidecar_thumb,
            )
        return web.json_response({"job": job}, status=202)

    def _resolve_retry_paths(orig) -> tuple[str, str | None]:
        stored = uploads.resolve_source(orig.source_type, orig.source_id)
        thumb_path = str(uploads.resolve_thumbnail(orig.thumbnail_id, for_publish=True)) if orig.thumbnail_id else None
        return str(stored.path), thumb_path

    async def handle_retry_job(request: web.Request) -> web.Response:
        job_id = request.match_info["job_id"]
        include_quota = request.query.get("include_quota", "") in ("1", "true", "yes")
        try:
            new_job = jobs.retry_failed_channels(
                job_id,
                live_channels.resolve_uids,
                resolve_paths=_resolve_retry_paths,
                include_quota_exceeded=include_quota,
            )
        except KeyError as exc:
            return web.json_response({"error": str(exc)}, status=404)
        except (FileNotFoundError, ValueError) as exc:
            return web.json_response({"error": str(exc)}, status=400)
        return web.json_response({"job": new_job}, status=202)

    # --- Video Generation & Sidecar Grid Handlers ---
    async def handle_generate(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "JSON body không hợp lệ."}, status=400)

        urls = [str(u).strip() for u in (body.get("urls") or []) if str(u).strip()]
        if not urls:
            return web.json_response({"error": "Vui lòng dán ít nhất 1 link Threads."}, status=400)

        bgm_volume_pct = (
            int(body["bgm_volume_pct"])
            if "bgm_volume_pct" in body and body["bgm_volume_pct"] is not None
            else None
        )
        sfx_volume_pct = (
            int(body["sfx_volume_pct"])
            if "sfx_volume_pct" in body and body["sfx_volume_pct"] is not None
            else None
        )
        bgm_enabled = (
            bool(body["bgm_enabled"])
            if "bgm_enabled" in body and body["bgm_enabled"] is not None
            else None
        )
        sfx_enabled = (
            bool(body["sfx_enabled"])
            if "sfx_enabled" in body and body["sfx_enabled"] is not None
            else None
        )

        created = gen_mgr.enqueue_urls(
            urls=urls,
            comment_mode=str(body.get("comment_mode") or cfg.comment_mode),
            max_comments=int(body.get("max_comments") or cfg.max_comments),
            voice_speed=float(body.get("voice_speed") or cfg.voice_speed),
            hide_username=bool(body.get("hide_username", False)),
            use_offline_normalizer=bool(body.get("use_offline_normalizer", True)),
            use_ai_normalizer=bool(body.get("use_ai_normalizer", True)),
            generate_high_ctr_metadata=bool(body.get("generate_high_ctr_metadata", True)),
            require_review=bool(body.get("require_review", False)),
            bgm_volume_pct=bgm_volume_pct,
            sfx_volume_pct=sfx_volume_pct,
            bgm_enabled=bgm_enabled,
            sfx_enabled=sfx_enabled,
            layout_dict=body.get("layout") if isinstance(body.get("layout"), dict) else None,
        )
        return web.json_response({"jobs": created}, status=202)

    async def handle_list_gen_jobs(_request: web.Request) -> web.Response:
        return web.json_response({"jobs": gen_mgr.list_jobs()})

    async def handle_get_gen_job(request: web.Request) -> web.Response:
        job_id = request.match_info["job_id"]
        job = gen_mgr.get_job(job_id)
        if job is None:
            return web.json_response({"error": "Không tìm thấy job tạo video."}, status=404)
        return web.json_response({"job": job})

    async def handle_approve_gen_job(request: web.Request) -> web.Response:
        job_id = request.match_info["job_id"]
        try:
            body = await request.json()
        except Exception:
            body = {}
        edited = body.get("segments") if isinstance(body, dict) else None
        try:
            job = gen_mgr.approve_job(job_id, edited_segments=edited)
        except KeyError as exc:
            return web.json_response({"error": str(exc)}, status=404)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        return web.json_response({"job": job})

    async def handle_cancel_gen_job(request: web.Request) -> web.Response:
        job_id = request.match_info["job_id"]
        try:
            job = gen_mgr.cancel_job(job_id)
        except KeyError as exc:
            return web.json_response({"error": str(exc)}, status=404)
        return web.json_response({"job": job})

    async def handle_pause_gen_job(request: web.Request) -> web.Response:
        job_id = request.match_info["job_id"]
        try:
            job = gen_mgr.pause_job(job_id)
        except KeyError as exc:
            return web.json_response({"error": str(exc)}, status=404)
        return web.json_response({"job": job})

    async def handle_resume_gen_job(request: web.Request) -> web.Response:
        job_id = request.match_info["job_id"]
        try:
            body = await request.json()
        except Exception:
            body = {}
        from_scratch = bool(
            (isinstance(body, dict) and body.get("from_scratch"))
            or request.query.get("from_scratch", "").lower() in ("1", "true", "yes")
        )
        try:
            job = gen_mgr.resume_job(job_id, from_scratch=from_scratch)
        except KeyError as exc:
            return web.json_response({"error": str(exc)}, status=404)
        return web.json_response({"job": job})

    async def handle_delete_gen_job(request: web.Request) -> web.Response:
        job_id = request.match_info["job_id"]
        try:
            gen_mgr.delete_job(job_id)
        except KeyError as exc:
            return web.json_response({"error": str(exc)}, status=404)
        return web.json_response({"ok": True, "job_id": job_id})

    async def handle_batch_gen_jobs(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "JSON body không hợp lệ."}, status=400)
        action = str(body.get("action") or "").strip()
        try:
            result = gen_mgr.batch_action(action)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        return web.json_response(result)

    async def handle_generated_videos(_request: web.Request) -> web.Response:
        return web.json_response({"videos": gen_mgr.list_generated_videos()})

    async def handle_delete_generated_video(request: web.Request) -> web.Response:
        video_rel_path = request.query.get("video_rel_path", "").strip()
        if not video_rel_path:
            try:
                body = await request.json()
                if isinstance(body, dict):
                    video_rel_path = str(body.get("video_rel_path") or "").strip()
            except Exception:
                pass
        if not video_rel_path:
            return web.json_response({"error": "Thiếu video_rel_path."}, status=400)

        if jobs.has_active_job_for_source("output", video_rel_path):
            return web.json_response(
                {"error": "Video đang trong hàng đợi hoặc đang tải lên kênh, vui lòng đợi hoàn tất trước khi xóa."},
                status=409,
            )

        try:
            result = await asyncio.to_thread(gen_mgr.delete_generated_video, video_rel_path)
        except FileNotFoundError as exc:
            return web.json_response({"error": str(exc)}, status=404)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except RuntimeError as exc:
            return web.json_response({"error": str(exc)}, status=409)
        return web.json_response(result)

    async def handle_put_generated_video_thumbnail(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "JSON body không hợp lệ."}, status=400)
        video_rel_path = str(body.get("video_rel_path") or "").strip()
        if not video_rel_path:
            return web.json_response({"error": "Thiếu video_rel_path."}, status=400)
        raw_tid = body.get("thumbnail_id")
        tid = str(raw_tid).strip() if raw_tid is not None else ""
        try:
            resolved_id, resolved_url = gen_mgr.update_sidecar_selected_thumbnail(video_rel_path, tid)
        except FileNotFoundError as exc:
            return web.json_response({"error": str(exc)}, status=404)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        return web.json_response(
            {
                "ok": True,
                "selected_thumbnail_id": resolved_id,
                "thumbnail_url": resolved_url,
            }
        )

    async def handle_ai_generate_metadata(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "JSON body không hợp lệ."}, status=400)

        source_type = str(body.get("source_type") or "").strip()
        source_id = str(body.get("source_id") or "").strip()
        video_filename = str(body.get("video_filename") or "").strip()
        current_title = str(body.get("title") or "")
        current_description = str(body.get("description") or "")
        raw_kw = body.get("keywords")
        current_keywords = [str(k).strip() for k in raw_kw if str(k).strip()] if isinstance(raw_kw, list) else None
        custom_prompt = str(body.get("prompt") or "")
        raw_plats = body.get("platforms")
        target_platforms = [str(p).strip() for p in raw_plats if str(p).strip()] if isinstance(raw_plats, list) else None

        if source_type == "upload" and source_id and not video_filename:
            try:
                stored_up = uploads.resolve_source("upload", source_id)
                video_filename = stored_up.filename
            except Exception:
                pass

        try:
            meta = await asyncio.to_thread(
                gen_mgr.regenerate_metadata_for_publish,
                source_type=source_type,
                source_id=source_id,
                video_filename=video_filename,
                current_title=current_title,
                current_description=current_description,
                current_keywords=current_keywords,
                custom_prompt=custom_prompt,
                target_platforms=target_platforms,
            )
        except (FileNotFoundError, ValueError) as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except GeminiClientError as exc:
            status_code = 400 if exc.missing_key else 502
            return web.json_response(
                {
                    "error": str(exc),
                    "error_code": "missing_gemini_key" if exc.missing_key else "gemini_error",
                },
                status=status_code,
            )
        except Exception as exc:
            return web.json_response({"error": f"Không thể tạo Metadata High CTR: {exc}"}, status=500)

        return web.json_response({"metadata": meta.to_dict()})

    # --- Studio Settings, AI Keys, Voice Studio & Media Folders Handlers ---
    async def handle_get_studio_settings(_request: web.Request) -> web.Response:
        payload = await asyncio.to_thread(studio_settings.get_public_payload)
        return web.json_response(payload)

    async def handle_put_studio_settings(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "JSON body không hợp lệ."}, status=400)
        try:
            payload = await asyncio.to_thread(studio_settings.update_settings, body)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except Exception as exc:
            return web.json_response({"error": f"Không thể lưu cài đặt: {exc}"}, status=500)
        return web.json_response(payload)

    async def handle_test_gemini(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            body = {}
        api_key = str(body.get("api_key") or "").strip() if isinstance(body, dict) else ""
        model = str(body.get("model") or "").strip() if isinstance(body, dict) else ""
        try:
            res = await asyncio.to_thread(
                studio_settings.test_gemini_connection,
                api_key=api_key,
                model=model,
            )
        except GeminiClientError as exc:
            status_code = 400 if exc.missing_key else 502
            return web.json_response({"error": str(exc)}, status=status_code)
        except Exception as exc:
            return web.json_response({"error": f"Kiểm tra Gemini thất bại: {exc}"}, status=502)
        return web.json_response(res)

    async def handle_upload_clone_sample(request: web.Request) -> web.Response:
        reader = await request.multipart()
        field = await reader.next()
        while field is not None and field.name != "file":
            field = await reader.next()
        if field is None:
            return web.json_response({"error": "Thiếu trường 'file' trong multipart form."}, status=400)

        filename = field.filename or "voice_sample.wav"
        chunks: list[bytes] = []
        total_bytes = 0
        max_bytes = 25 * 1024 * 1024
        try:
            while True:
                chunk = await field.read_chunk(256 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    return web.json_response({"error": "File âm thanh mẫu vượt quá 25 MB."}, status=400)
                chunks.append(chunk)
            saved = await asyncio.to_thread(studio_settings.save_clone_sample, filename, b"".join(chunks))
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except Exception as exc:
            return web.json_response({"error": f"Không thể lưu file mẫu: {exc}"}, status=500)
        return web.json_response({"sample": saved}, status=201)

    async def handle_list_voices(_request: web.Request) -> web.Response:
        payload = await asyncio.to_thread(studio_settings.list_voices_payload)
        return web.json_response(payload)

    async def handle_preview_voice(request: web.Request) -> web.StreamResponse:
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "JSON body không hợp lệ."}, status=400)
        text = str(body.get("text") or "").strip()
        voice_id = str(body.get("voice_id") or "").strip()
        speed = body.get("speed")
        try:
            wav_path, cache_hit = await asyncio.to_thread(
                studio_settings.synthesize_voice_preview,
                text=text,
                voice_id=voice_id,
                speed=float(speed) if speed is not None else None,
            )
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except Exception as exc:
            return web.json_response({"error": f"Không thể tạo giọng nghe thử: {exc}"}, status=500)
        return web.FileResponse(
            path=wav_path,
            headers={
                "Cache-Control": "no-store",
                "X-Preview-Cache": "hit" if cache_hit else "miss",
            },
        )

    # --- Accounts, Browser Profiles & Multi-Threaded Channel Scanning Handlers ---
    async def handle_get_account_settings(_request: web.Request) -> web.Response:
        return web.json_response(acct_mgr.get_settings_payload())

    async def handle_put_account_settings(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "JSON body không hợp lệ."}, status=400)

        browser_provider = body.get("browser_provider")
        donut_api_host = body.get("donut_api_host")
        donut_api_key = body.get("donut_api_key")
        clear_key = bool(body.get("clear_donut_api_key", False))

        try:
            result = await asyncio.to_thread(
                acct_mgr.update_settings,
                browser_provider=str(browser_provider) if browser_provider is not None else None,
                donut_api_host=str(donut_api_host) if donut_api_host is not None else None,
                donut_api_key=str(donut_api_key) if donut_api_key is not None else None,
                clear_donut_api_key=clear_key,
            )
        except (KeyError, ValueError) as exc:
            return web.json_response({"error": str(exc)}, status=400)
        return web.json_response(result)

    async def handle_list_profiles(request: web.Request) -> web.Response:
        provider_id = request.query.get("provider_id", "").strip() or None
        try:
            snap = await asyncio.to_thread(acct_mgr.list_profiles_snapshot, provider_id)
        except KeyError as exc:
            return web.json_response({"error": str(exc)}, status=404)
        return web.json_response(snap)

    async def handle_create_profile(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "JSON body không hợp lệ."}, status=400)

        name = str(body.get("name", "")).strip()
        proxy = str(body.get("proxy", "")).strip()
        os_name = str(body.get("os_name", "macos")).strip() or "macos"
        provider_id = str(body.get("provider_id", "")).strip() or None

        try:
            created = await asyncio.to_thread(
                acct_mgr.create_profile,
                name,
                proxy=proxy,
                os_name=os_name,
                provider_id=provider_id,
            )
        except (ValueError, KeyError) as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except Exception as exc:
            return web.json_response({"error": f"Không thể tạo profile: {exc}"}, status=500)
        return web.json_response({"profile": created}, status=201)

    async def handle_update_profile(request: web.Request) -> web.Response:
        profile_id = request.match_info["profile_id"]
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "JSON body không hợp lệ."}, status=400)

        name = str(body["name"]).strip() if "name" in body and body["name"] is not None else None
        proxy = str(body["proxy"]).strip() if "proxy" in body and body["proxy"] is not None else None
        os_name = str(body["os_name"]).strip() if "os_name" in body and body["os_name"] is not None else None
        provider_id = str(body.get("provider_id", "")).strip() or None

        try:
            updated = await asyncio.to_thread(
                acct_mgr.update_profile,
                profile_id,
                name=name,
                proxy=proxy,
                os_name=os_name,
                provider_id=provider_id,
            )
        except KeyError as exc:
            return web.json_response({"error": str(exc)}, status=404)
        except (ValueError, RuntimeError) as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except Exception as exc:
            return web.json_response({"error": f"Không thể cập nhật profile: {exc}"}, status=500)
        return web.json_response({"profile": updated})

    async def handle_start_profile(request: web.Request) -> web.Response:
        profile_id = request.match_info["profile_id"]
        try:
            body = await request.json()
        except Exception:
            body = {}
        provider_id = str(body.get("provider_id", "")).strip() or request.query.get("provider_id", "").strip() or None
        open_url = str(body.get("open_url", "")).strip() or None
        raw_headless = body.get("headless")
        headless: bool | None = raw_headless if isinstance(raw_headless, bool) else None

        try:
            result = await asyncio.to_thread(
                acct_mgr.start_profile,
                profile_id,
                provider_id=provider_id,
                open_url=open_url,
                headless=headless,
            )
        except DonutPlanRequiredError as exc:
            return web.json_response(
                {"error": str(exc), "error_code": "donut_plan_required"},
                status=402,
            )
        except KeyError as exc:
            return web.json_response({"error": str(exc)}, status=404)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except Exception as exc:
            return web.json_response({"error": str(exc)}, status=500)
        return web.json_response(result)

    async def handle_kill_profile(request: web.Request) -> web.Response:
        profile_id = request.match_info["profile_id"]
        try:
            body = await request.json()
        except Exception:
            body = {}
        provider_id = str(body.get("provider_id", "")).strip() or request.query.get("provider_id", "").strip() or None

        try:
            result = await asyncio.to_thread(
                acct_mgr.kill_profile,
                profile_id,
                provider_id=provider_id,
            )
        except DonutPlanRequiredError as exc:
            return web.json_response(
                {"error": str(exc), "error_code": "donut_plan_required"},
                status=402,
            )
        except KeyError as exc:
            return web.json_response({"error": str(exc)}, status=404)
        except Exception as exc:
            return web.json_response({"error": str(exc)}, status=500)
        return web.json_response(result)

    async def handle_delete_profile(request: web.Request) -> web.Response:
        profile_id = request.match_info["profile_id"]
        provider_id = request.query.get("provider_id", "").strip() or None
        delete_channels = request.query.get("delete_channels", "").strip().lower() in ("1", "true", "yes")
        resolved_prov = (provider_id or cfg.browser_provider or "camoufox").strip().lower()

        try:
            await asyncio.to_thread(
                acct_mgr.delete_profile,
                profile_id,
                provider_id=provider_id,
            )
        except KeyError as exc:
            return web.json_response({"error": str(exc)}, status=404)
        except (ValueError, RuntimeError) as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except Exception as exc:
            return web.json_response({"error": str(exc)}, status=500)

        removed_channels = 0
        if delete_channels:
            removed_channels = live_channels.remove_by_profile(resolved_prov, profile_id)
            if removed_channels > 0:
                jobs.emit_event("channels_updated", {"channels": _build_channels_payload()})

        return web.json_response({"ok": True, "removed_channels": removed_channels})

    async def handle_threads_login(_request: web.Request) -> web.Response:
        try:
            result = await asyncio.to_thread(acct_mgr.open_threads_login)
        except Exception as exc:
            return web.json_response({"error": str(exc)}, status=500)
        return web.json_response(result)

    async def handle_add_channel(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "JSON body không hợp lệ."}, status=400)

        platform = str(body.get("platform", "")).strip().lower()
        profile_id = str(body.get("profile_id", "")).strip()
        provider_id = str(body.get("provider_id", "") or cfg.browser_provider or "camoufox").strip().lower()
        account_id = str(body.get("account_id", "")).strip()
        display_name = str(body.get("display_name", "")).strip()
        handle = str(body.get("handle", "")).strip()

        if platform not in PLATFORM_LABELS:
            return web.json_response({"error": f"Nền tảng '{platform}' không hợp lệ."}, status=400)
        if not profile_id or not account_id or not display_name:
            return web.json_response(
                {"error": "Vui lòng chọn Profile chủ quản và nhập đầy đủ Account ID, Tên kênh."},
                status=400,
            )
        if handle and not handle.startswith("@") and platform in ("youtube", "tiktok", "threads", "instagram"):
            handle = f"@{handle}"

        ch = SocialChannel(
            platform=platform,
            account_id=account_id,
            display_name=display_name,
            handle=handle,
            profile_id=profile_id,
            provider_id=provider_id,
        )
        saved = live_channels.upsert_manual(ch)
        jobs.emit_event("channels_updated", {"channels": _build_channels_payload()})
        return web.json_response({"channel": _serialize_channel(saved)}, status=201)

    def _clean_hashtag_list(raw: object) -> list[str]:
        if not isinstance(raw, list):
            raise ValueError("Danh sách hashtag phải là mảng.")
        out: list[str] = []
        seen: set[str] = set()
        for item in raw:
            token = str(item or "").strip().lstrip("#").strip()
            if not token:
                continue
            key = token.lower()
            if key in seen:
                continue
            seen.add(key)
            out.append(token)
        return out

    def _clean_schedule_list(raw: object) -> list[str]:
        if not isinstance(raw, list):
            raise ValueError("Danh sách lịch đăng phải là mảng.")
        out: set[str] = set()
        for item in raw:
            s = str(item or "").strip()
            if not s:
                continue
            if ":" in s:
                parts = s.split(":", 1)
                if not (parts[0].isdigit() and parts[1].isdigit()):
                    raise ValueError(f"Giờ đăng không hợp lệ: '{s}'. Dùng định dạng HH:MM (VD: 02:00, 14:30).")
                h, m = int(parts[0]), int(parts[1])
            elif s.isdigit():
                h, m = int(s), 0
            else:
                raise ValueError(f"Giờ đăng không hợp lệ: '{s}'. Dùng định dạng HH:MM (VD: 02:00, 14:30).")
            if not (0 <= h <= 23 and 0 <= m <= 59):
                raise ValueError(f"Giờ đăng ngoài phạm vi 00:00–23:59: '{s}'.")
            out.add(f"{h:02d}:{m:02d}")
        return sorted(out)

    async def handle_update_channel(request: web.Request) -> web.Response:
        uid = request.match_info["uid"]
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "JSON body không hợp lệ."}, status=400)
        if not isinstance(body, dict):
            return web.json_response({"error": "Payload phải là JSON object."}, status=400)

        try:
            display_name = str(body["display_name"]).strip() if "display_name" in body and body["display_name"] is not None else None
            handle = str(body["handle"]).strip() if "handle" in body and body["handle"] is not None else None
            custom_hashtags = _clean_hashtag_list(body["custom_hashtags"]) if "custom_hashtags" in body and body["custom_hashtags"] is not None else None
            posting_schedule = _clean_schedule_list(body["posting_schedule"]) if "posting_schedule" in body and body["posting_schedule"] is not None else None
            topic_description = str(body["topic_description"]) if "topic_description" in body and body["topic_description"] is not None else None

            updated = live_channels.update_channel_settings(
                uid,
                display_name=display_name,
                handle=handle,
                custom_hashtags=custom_hashtags,
                posting_schedule=posting_schedule,
                topic_description=topic_description,
            )
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

        if updated is None:
            return web.json_response({"error": "Không tìm thấy kênh cần cập nhật."}, status=404)

        jobs.emit_event("channels_updated", {"channels": _build_channels_payload()})
        return web.json_response({"channel": _serialize_channel(updated)})

    async def handle_delete_channel(request: web.Request) -> web.Response:
        uid = request.match_info["uid"]
        if not live_channels.remove(uid):
            return web.json_response({"error": "Không tìm thấy kênh cần xóa."}, status=404)
        jobs.emit_event("channels_updated", {"channels": _build_channels_payload()})
        return web.json_response({"ok": True})

    async def handle_bulk_delete_channels(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "JSON body không hợp lệ."}, status=400)
        uids = [str(u).strip() for u in (body.get("uids") or []) if str(u).strip()]
        if not uids:
            return web.json_response({"error": "Danh sách kênh cần xóa đang trống."}, status=400)
        removed = live_channels.remove_many(uids)
        if removed > 0:
            jobs.emit_event("channels_updated", {"channels": _build_channels_payload()})
        return web.json_response({"ok": True, "removed": removed})

    async def handle_clear_channel_quota(request: web.Request) -> web.Response:
        uid = request.match_info["uid"]
        ch = live_channels.clear_quota(uid)
        if ch is None:
            return web.json_response({"error": "Không tìm thấy kênh."}, status=404)
        jobs.emit_event("channels_updated", {"channels": _build_channels_payload()})
        return web.json_response({"ok": True, "channel": _serialize_channel(ch)})

    async def handle_clear_channel_warning(request: web.Request) -> web.Response:
        uid = request.match_info["uid"]
        try:
            body = await request.json()
        except Exception:
            body = {}
        code = str(body.get("code", "")).strip() or request.query.get("code", "").strip() or None
        ch = live_channels.clear_warning(uid, code=code)
        if ch is None:
            return web.json_response({"error": "Không tìm thấy kênh."}, status=404)
        jobs.emit_event("channels_updated", {"channels": _build_channels_payload()})
        return web.json_response({"ok": True, "channel": _serialize_channel(ch)})

    async def handle_get_scan_state(_request: web.Request) -> web.Response:
        return web.json_response({"scan": acct_mgr.get_scan_state()})

    async def handle_start_scan(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            body = {}
        provider_id = str(body.get("provider_id", "")).strip() or None
        raw_pids = body.get("profile_ids")
        profile_ids = [str(x).strip() for x in raw_pids if str(x).strip()] if isinstance(raw_pids, list) else None
        raw_plats = body.get("platforms")
        platforms = [str(x).strip() for x in raw_plats if str(x).strip()] if isinstance(raw_plats, list) else None
        concurrency = int(body.get("concurrency") or 2)

        try:
            scan_snap = await asyncio.to_thread(
                acct_mgr.start_scan,
                provider_id=provider_id,
                profile_ids=profile_ids,
                platforms=platforms,
                concurrency=concurrency,
            )
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except RuntimeError as exc:
            return web.json_response({"error": str(exc)}, status=409)
        except Exception as exc:
            return web.json_response({"error": str(exc)}, status=500)
        return web.json_response({"scan": scan_snap}, status=202)

    async def handle_events(request: web.Request) -> web.StreamResponse:
        resp = web.StreamResponse(
            status=200,
            headers={
                "Content-Type": "text/event-stream",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )
        await resp.prepare(request)
        q = jobs.subscribe()
        try:
            init_payload = json.dumps(
                {
                    "jobs": jobs.list_jobs(),
                    "gen_jobs": gen_mgr.list_jobs(),
                    "generated_videos": gen_mgr.list_generated_videos(),
                    "scan_state": acct_mgr.get_scan_state(),
                },
                ensure_ascii=False,
            )
            await resp.write(f"event: snapshot\ndata: {init_payload}\n\n".encode("utf-8"))
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15.0)
                    data_str = json.dumps(msg["data"], ensure_ascii=False)
                    await resp.write(f"event: {msg['event']}\ndata: {data_str}\n\n".encode("utf-8"))
                except asyncio.TimeoutError:
                    await resp.write(b": ping\n\n")
        except (asyncio.CancelledError, ConnectionResetError):
            pass
        finally:
            jobs.unsubscribe(q)
        return resp

    # --- Static Frontend Handler ---
    async def handle_spa(request: web.Request) -> web.StreamResponse:
        if not frontend_dist.exists():
            return web.Response(
                text=(
                    "<h2>Threads Studio Web Publisher</h2>"
                    "<p>Frontend React chưa được build (thiếu <code>web/dist/</code>).</p>"
                    "<p>Chạy <code>cd web && npm install && npm run build</code> rồi tải lại trang.</p>"
                ),
                content_type="text/html",
                status=503,
            )

        rel = request.match_info.get("tail", "").lstrip("/")
        if rel:
            candidate = (frontend_dist / rel).resolve()
            if candidate.is_relative_to(frontend_dist) and candidate.is_file():
                return web.FileResponse(path=candidate)

        index_file = frontend_dist / "index.html"
        if index_file.is_file():
            return web.FileResponse(path=index_file)
        return web.Response(text="index.html not found", status=404)

    app.router.add_get("/api/health", handle_health)
    app.router.add_get("/api/settings", handle_get_studio_settings)
    app.router.add_put("/api/settings", handle_put_studio_settings)
    app.router.add_post("/api/settings/test-gemini", handle_test_gemini)
    app.router.add_post("/api/settings/clone-sample", handle_upload_clone_sample)
    app.router.add_get("/api/voices", handle_list_voices)
    app.router.add_post("/api/voices/preview", handle_preview_voice)
    app.router.add_get("/api/accounts/settings", handle_get_account_settings)
    app.router.add_put("/api/accounts/settings", handle_put_account_settings)
    app.router.add_get("/api/profiles", handle_list_profiles)
    app.router.add_post("/api/profiles", handle_create_profile)
    app.router.add_patch("/api/profiles/{profile_id}", handle_update_profile)
    app.router.add_post("/api/profiles/threads-login", handle_threads_login)
    app.router.add_post("/api/profiles/{profile_id}/start", handle_start_profile)
    app.router.add_post("/api/profiles/{profile_id}/kill", handle_kill_profile)
    app.router.add_delete("/api/profiles/{profile_id}", handle_delete_profile)

    app.router.add_get("/api/channels", handle_channels)
    app.router.add_post("/api/channels", handle_add_channel)
    app.router.add_patch("/api/channels/{uid}", handle_update_channel)
    app.router.add_get("/api/channels/scan", handle_get_scan_state)
    app.router.add_post("/api/channels/scan", handle_start_scan)
    app.router.add_post("/api/channels/bulk-delete", handle_bulk_delete_channels)
    app.router.add_post("/api/channels/{uid}/clear-quota", handle_clear_channel_quota)
    app.router.add_post("/api/channels/{uid}/clear-warning", handle_clear_channel_warning)
    app.router.add_delete("/api/channels/{uid}", handle_delete_channel)

    app.router.add_get("/api/outputs", handle_outputs)
    app.router.add_get("/api/outputs/thumbnails", handle_output_thumbnails)
    app.router.add_post("/api/uploads", handle_upload)
    app.router.add_get("/api/media/preview", handle_preview)
    app.router.add_post("/api/thumbnails", handle_thumbnail_upload)
    app.router.add_get("/api/thumbnails/preview", handle_thumbnail_preview)
    app.router.add_get("/api/jobs", handle_list_jobs)
    app.router.add_get("/api/jobs/events", handle_events)
    app.router.add_get("/api/jobs/{job_id}", handle_get_job)
    app.router.add_post("/api/publish", handle_publish)
    app.router.add_post("/api/jobs/{job_id}/retry", handle_retry_job)
    app.router.add_post("/api/generate", handle_generate)
    app.router.add_get("/api/generate/jobs", handle_list_gen_jobs)
    app.router.add_post("/api/generate/jobs/batch", handle_batch_gen_jobs)
    app.router.add_get("/api/generate/jobs/{job_id}", handle_get_gen_job)
    app.router.add_delete("/api/generate/jobs/{job_id}", handle_delete_gen_job)
    app.router.add_post("/api/generate/jobs/{job_id}/approve", handle_approve_gen_job)
    app.router.add_post("/api/generate/jobs/{job_id}/pause", handle_pause_gen_job)
    app.router.add_post("/api/generate/jobs/{job_id}/resume", handle_resume_gen_job)
    app.router.add_post("/api/generate/jobs/{job_id}/cancel", handle_cancel_gen_job)
    app.router.add_get("/api/generated-videos", handle_generated_videos)
    app.router.add_delete("/api/generated-videos", handle_delete_generated_video)
    app.router.add_put("/api/generated-videos/thumbnail", handle_put_generated_video_thumbnail)
    app.router.add_post("/api/ai/generate-metadata", handle_ai_generate_metadata)

    # Modular Local API v1 (`/api/v1/threads/*`, `/api/v1/tts/*`)
    register_api_v1_routes(
        app,
        threads_service=threads_svc,
        tts_service=tts_svc,
    )

    app.router.add_get("/", handle_spa)
    app.router.add_get("/{tail:.*}", handle_spa)
    return app


def run_server(host: str = "127.0.0.1", port: int = 8081, open_browser: bool = True) -> None:
    load_dotenv_if_present()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    app = create_app()
    url = f"http://{host}:{port}"
    logger.info(
        "Threads Studio Web Publisher đang chạy tại %s (BROWSER_HEADLESS=%s)",
        url,
        resolve_browser_headless(default=False),
    )

    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open_new_tab(url)).start()

    web.run_app(app, host=host, port=port, print=None)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Threads Studio Standalone Web Publisher (Port 8081)")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (mặc định: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8081, help="Bind port (mặc định: 8081)")
    parser.add_argument("--no-browser", action="store_true", help="Không tự mở trình duyệt khi khởi động")
    args = parser.parse_args(argv)
    run_server(host=args.host, port=args.port, open_browser=not args.no_browser)
    return 0
