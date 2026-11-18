"""Multi-channel publishing orchestrator grouping tasks by (provider_id, profile_id)."""
from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
import logging
import sys
from typing import Callable

from playwright.sync_api import BrowserContext

from ..core.config import project_root
from .browser_provider import get_provider, resolve_browser_headless
from .channel_store import SocialChannel

logger = logging.getLogger("threadstudio")


def _import_multi_uploader():
    root_str = str(project_root())
    if root_str not in sys.path:
        sys.path.insert(0, root_str)
    from uploaders.multi_uploader import UnifiedPostConfig, run_multi_upload_in_context  # noqa: E402

    return UnifiedPostConfig, run_multi_upload_in_context


@dataclass
class PublishRequest:
    video_path: str
    title: str
    description: str = ""
    keywords: list[str] = field(default_factory=list)
    visibility: str = "PUBLIC"  # "PUBLIC" | "PRIVATE" | "UNLISTED"
    publish_at: str | None = None
    thumbnail_path: str | None = None
    dry_run: bool = False


_QUOTA_EXCEEDED_MARKERS = (
    "giới hạn tải video lên hằng ngày",
    "đã hết lượt upload",
    "daily upload limit",
    "upload limit reached",
    "too many uploads",
    "vượt quá giới hạn đăng",
)


def classify_publish_error(raw_error: str) -> tuple[str, str]:
    """Classify raw uploader error into (error_code, user_facing_detail)."""
    cleaned = (raw_error or "").strip()
    lower = cleaned.lower()
    if any(marker in lower for marker in _QUOTA_EXCEEDED_MARKERS):
        return (
            "quota_exceeded",
            "Đã hết lượt upload trong ngày — cần xác minh kênh hoặc đợi 24 giờ.",
        )
    return ("error", cleaned or "Lỗi không xác định.")


@dataclass
class PublishChannelResult:
    channel: SocialChannel
    ok: bool
    detail: str
    video_link: str = ""
    error_code: str = ""


def _build_profile_batches(channels: list[SocialChannel]) -> list[tuple[SocialChannel | None, SocialChannel | None]]:
    """Pair up YouTube + TikTok channels within the same profile; extra same-platform channels run sequentially."""
    yt_list = [c for c in channels if c.platform == "youtube"]
    tt_list = [c for c in channels if c.platform == "tiktok"]
    batches: list[tuple[SocialChannel | None, SocialChannel | None]] = []
    max_len = max(len(yt_list), len(tt_list))
    for i in range(max_len):
        yt = yt_list[i] if i < len(yt_list) else None
        tt = tt_list[i] if i < len(tt_list) else None
        batches.append((yt, tt))
    return batches


def publish_to_channels(
    channels: list[SocialChannel],
    request: PublishRequest,
    *,
    max_workers: int = 2,
    on_log: Callable[[str], None] | None = None,
) -> list[PublishChannelResult]:
    """Publish a video to selected channels, grouped safely by (provider_id, profile_id)."""
    if not channels:
        return []

    UnifiedPostConfig, run_multi_upload_in_context = _import_multi_uploader()

    def _emit(msg: str) -> None:
        logger.info(msg)
        if on_log:
            on_log(msg)

    unsupported: list[PublishChannelResult] = []
    grouped: dict[tuple[str, str], list[SocialChannel]] = defaultdict(list)
    for ch in channels:
        if ch.platform not in ("youtube", "tiktok"):
            unsupported.append(
                PublishChannelResult(
                    channel=ch,
                    ok=False,
                    detail=f"Nền tảng '{ch.platform_label}' chưa có script uploader.",
                )
            )
            continue
        grouped[(ch.provider_id or "camoufox", ch.profile_id)].append(ch)

    def _run_group(provider_id: str, profile_id: str, group_channels: list[SocialChannel]) -> list[PublishChannelResult]:
        prov = get_provider(provider_id)
        if prov is None:
            return [
                PublishChannelResult(
                    channel=ch,
                    ok=False,
                    detail=f"Không tìm thấy BrowserProvider '{provider_id}'.",
                )
                for ch in group_channels
            ]

        batches = _build_profile_batches(group_channels)
        group_results: list[PublishChannelResult] = []

        def _session_task(context: BrowserContext) -> list[PublishChannelResult]:
            out: list[PublishChannelResult] = []
            for yt_ch, tt_ch in batches:
                targets: list[str] = []
                if yt_ch:
                    targets.append("youtube")
                if tt_ch:
                    targets.append("tiktok")

                cfg = UnifiedPostConfig(
                    video_path=request.video_path,
                    title=request.title,
                    description=request.description,
                    thumbnail_path=request.thumbnail_path or None,
                    keywords=list(request.keywords),
                    publish_at=request.publish_at or None,
                    targets=targets,
                    youtube_channel_id=yt_ch.account_id if yt_ch else None,
                    youtube_channel_handle=yt_ch.handle if yt_ch else None,
                    youtube_channel_name=yt_ch.display_name if yt_ch else None,
                    visibility=request.visibility,
                    dry_run=request.dry_run,
                )

                names = ", ".join(c.display_name for c in (yt_ch, tt_ch) if c is not None)
                _emit(f"[Đăng Bài] ({provider_id}) Đang upload lên: {names} ({request.visibility})...")
                raw_res = run_multi_upload_in_context(context, cfg)

                if yt_ch:
                    r = raw_res.get("youtube", {})
                    if r.get("ok"):
                        res_obj = r.get("result") or {}
                        link = str(res_obj.get("video_link", ""))
                        vis = str(res_obj.get("visibility", request.visibility))
                        thumb_note = str(res_obj.get("thumbnail_note") or "").strip()
                        detail_msg = f"Thành công ({vis})" + (" [Dry-run]" if request.dry_run else "")
                        if thumb_note:
                            _emit(f"[Đăng Bài] ⚠ ({yt_ch.display_name}) {thumb_note}")
                            detail_msg += f" · ⚠ {thumb_note}"
                        out.append(
                            PublishChannelResult(
                                channel=yt_ch,
                                ok=True,
                                detail=detail_msg,
                                video_link=link,
                            )
                        )
                    else:
                        err_code, err_detail = classify_publish_error(str(r.get("error", "Lỗi")))
                        out.append(
                            PublishChannelResult(
                                channel=yt_ch,
                                ok=False,
                                detail=err_detail,
                                error_code=err_code,
                            )
                        )

                if tt_ch:
                    r = raw_res.get("tiktok", {})
                    if r.get("ok"):
                        res_obj = r.get("result") or {}
                        vis = str(res_obj.get("visibility", request.visibility))
                        out.append(
                            PublishChannelResult(
                                channel=tt_ch,
                                ok=True,
                                detail=f"Thành công ({vis})" + (" [Dry-run]" if request.dry_run else ""),
                            )
                        )
                    else:
                        err_code, err_detail = classify_publish_error(str(r.get("error", "Lỗi")))
                        out.append(
                            PublishChannelResult(
                                channel=tt_ch,
                                ok=False,
                                detail=err_detail,
                                error_code=err_code,
                            )
                        )
            return out

        try:
            is_headless = resolve_browser_headless(default=False)
            _emit(
                f"[Đăng Bài] Đang kết nối profile {profile_id[:10]} ({provider_id}, headless={is_headless})..."
            )
            group_results.extend(
                prov.run_in_session(profile_id, _session_task, auto_start=True, headless=is_headless)
            )
        except Exception as exc:
            for ch in group_channels:
                group_results.append(PublishChannelResult(channel=ch, ok=False, detail=str(exc)))

        return group_results

    results: list[PublishChannelResult] = list(unsupported)
    if not grouped:
        return results

    workers = min(max(1, max_workers), len(grouped))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="ts-publish") as pool:
        futures = [
            pool.submit(_run_group, pid, prof_id, ch_list)
            for (pid, prof_id), ch_list in grouped.items()
        ]
        for fut in as_completed(futures):
            results.extend(fut.result())

    return results
