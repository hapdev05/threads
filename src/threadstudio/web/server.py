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
from ..services.donut_provider import DonutProvider
from .generation_manager import GenerationManager
from .job_manager import JobManager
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

    def sync_quota_state(self, quota_uids: list[str], success_uids: list[str]) -> bool:
        """Persist or clear 24h quota_exhausted_at timestamps on affected channels."""
        if not quota_uids and not success_uids:
            return False
        with self._lock:
            mtime = self._read_mtime()
            if mtime != self._last_mtime:
                self._store.load()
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
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return resp


def create_app(
    *,
    settings: AppSettings | None = None,
    channel_store: ChannelStore | None = None,
    upload_store: UploadStore | None = None,
    job_manager: JobManager | None = None,
    generation_manager: GenerationManager | None = None,
    dist_dir: Path | None = None,
    register_default_providers: bool = True,
) -> web.Application:
    cfg = settings or AppSettings.load()
    if register_default_providers:
        _ensure_providers(cfg)

    live_channels = _LiveChannelStore(channel_store or ChannelStore())
    uploads = upload_store or UploadStore(output_dir=cfg.resolved_output_root())
    jobs = job_manager or JobManager()
    gen_mgr = generation_manager or GenerationManager(cfg, emit_event=jobs.emit_event)

    def _build_channels_payload() -> list[dict]:
        ch_list = live_channels.list_channels()
        out = []
        for ch in ch_list:
            d = ch.to_dict()
            d["platform_label"] = PLATFORM_LABELS.get(ch.platform, ch.platform.capitalize())
            d["supported"] = ch.platform in SUPPORTED_PLATFORMS
            exhausted, exhausted_at = _is_channel_quota_exhausted(ch)
            d["quota_exhausted"] = exhausted
            d["quota_exhausted_at"] = exhausted_at
            out.append(d)
        return out

    def _sync_sidecar_on_publish_finish(job_dict: dict) -> None:
        channels = job_dict.get("channels") or []
        quota_uids = [str(c.get("uid")) for c in channels if c.get("status") == "quota_exceeded" and c.get("uid")]
        success_uids = [str(c.get("uid")) for c in channels if c.get("status") == "success" and c.get("uid")]
        if live_channels.sync_quota_state(quota_uids, success_uids):
            jobs.emit_event("channels_updated", {"channels": _build_channels_payload()})

        if job_dict.get("source_type") != "output":
            return
        source_id = str(job_dict.get("source_id") or "")
        if not source_id:
            return
        links = [str(c.get("video_link")) for c in channels if c.get("video_link")]
        any_ok = any(c.get("status") == "success" for c in channels)
        gen_mgr.update_sidecar_publish_status(
            source_id,
            "published" if any_ok else "pending",
            links=links,
        )

    if jobs._on_job_finished is None:
        jobs._on_job_finished = _sync_sidecar_on_publish_finish

    frontend_dist = (dist_dir or (project_root() / "web" / "dist")).resolve()

    app = web.Application(
        client_max_size=1024 * 1024 * 1024,  # 1 GB max upload
        middlewares=[_cors_middleware],
    )

    async def on_startup(_app: web.Application) -> None:
        jobs.bind_loop(asyncio.get_running_loop())

    async def on_cleanup(_app: web.Application) -> None:
        jobs.shutdown()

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
                thumbnail_path = str(uploads.resolve_thumbnail(thumbnail_id))
            except FileNotFoundError as exc:
                return web.json_response({"error": str(exc)}, status=400)

        selected_channels = live_channels.resolve_uids(channel_uids)
        if not selected_channels:
            return web.json_response({"error": "Không tìm thấy các kênh đã chọn trong ChannelStore."}, status=400)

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
            gen_mgr.update_sidecar_publish_status(stored.source_id, "publishing")
        return web.json_response({"job": job}, status=202)

    def _resolve_retry_paths(orig) -> tuple[str, str | None]:
        stored = uploads.resolve_source(orig.source_type, orig.source_id)
        thumb_path = str(uploads.resolve_thumbnail(orig.thumbnail_id)) if orig.thumbnail_id else None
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

        created = gen_mgr.enqueue_urls(
            urls=urls,
            comment_mode=str(body.get("comment_mode") or cfg.comment_mode),
            max_comments=int(body.get("max_comments") or cfg.max_comments),
            voice_speed=float(body.get("voice_speed") or cfg.voice_speed),
            hide_username=bool(body.get("hide_username", False)),
            require_review=bool(body.get("require_review", True)),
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

    async def handle_generated_videos(_request: web.Request) -> web.Response:
        return web.json_response({"videos": gen_mgr.list_generated_videos()})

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
    app.router.add_get("/api/channels", handle_channels)
    app.router.add_get("/api/outputs", handle_outputs)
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
    app.router.add_get("/api/generate/jobs/{job_id}", handle_get_gen_job)
    app.router.add_post("/api/generate/jobs/{job_id}/approve", handle_approve_gen_job)
    app.router.add_post("/api/generate/jobs/{job_id}/cancel", handle_cancel_gen_job)
    app.router.add_get("/api/generated-videos", handle_generated_videos)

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
