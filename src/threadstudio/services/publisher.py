"""Multi-channel publishing orchestrator grouping tasks by (provider_id, profile_id)."""
from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
import logging
import sys
from typing import Any, Callable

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
class ChannelWarning:
    """Extensible non-fatal warning emitted during channel upload (e.g. phone verification needed)."""

    code: str
    badge: str
    message: str
    scope: str = "job"  # "job" | "channel"

    def to_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "badge": self.badge,
            "message": self.message,
            "scope": "channel" if self.scope == "channel" else "job",
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ChannelWarning:
        return cls(
            code=str(raw.get("code", "warning")).strip() or "warning",
            badge=str(raw.get("badge", "Cảnh báo")).strip() or "Cảnh báo",
            message=str(raw.get("message", "")).strip(),
            scope="channel" if str(raw.get("scope", "job")).strip() == "channel" else "job",
        )


WARNING_CATALOG: dict[str, dict[str, str]] = {
    "yt_thumb_phone_verify": {
        "badge": "Cần verify SĐT",
        "message": "Video đã đăng nhưng chưa gắn được Thumbnail — cần xác minh SĐT trên YouTube Studio để mở khóa.",
        "scope": "channel",
    },
    "yt_thumb_rejected": {
        "badge": "Thumbnail bị từ chối",
        "message": "Video đã đăng nhưng YouTube từ chối file ảnh bìa đã chọn.",
        "scope": "job",
    },
    "yt_thumb_timeout": {
        "badge": "Chưa lưu được Thumbnail",
        "message": "Video đã đăng nhưng quá thời gian chờ YouTube lưu ảnh bìa.",
        "scope": "job",
    },
    "yt_thumb_missing_editor": {
        "badge": "Không thấy ô Thumbnail",
        "message": "Video đã đăng nhưng không tìm thấy khung gắn Thumbnail trên YouTube Studio.",
        "scope": "job",
    },
    "tiktok_cover_skipped": {
        "badge": "Chưa gắn ảnh bìa",
        "message": "Video đã đăng nhưng chưa áp được ảnh bìa rời trên TikTok.",
        "scope": "job",
    },
    "copyright_audio_check": {
        "badge": "Cảnh báo bản quyền nhạc",
        "message": "Bước kiểm tra phát hiện cảnh báo âm thanh nhưng video vẫn được phép đăng.",
        "scope": "job",
    },
    "metadata_truncated": {
        "badge": "Đã cắt gọn nội dung",
        "message": "Tiêu đề hoặc Hashtag vượt giới hạn ký tự của nền tảng nên đã tự động cắt gọn.",
        "scope": "job",
    },
}


def build_channel_warning(
    code: str,
    custom_message: str = "",
    *,
    custom_badge: str = "",
    custom_scope: str = "",
) -> ChannelWarning:
    """Resolve a structured ChannelWarning from WARNING_CATALOG with safe fallback for future codes."""
    clean_code = (code or "").strip()
    if not clean_code and custom_message:
        low = custom_message.lower()
        if any(k in low for k in ("sđt", "số điện thoại", "phone", "verify", "xác minh", "mở khóa")):
            clean_code = "yt_thumb_phone_verify"
        elif "từ chối" in low or "reject" in low:
            clean_code = "yt_thumb_rejected"
        elif "quá thời gian" in low or "timeout" in low:
            clean_code = "yt_thumb_timeout"
        else:
            clean_code = "publish_warning"

    spec = WARNING_CATALOG.get(clean_code or "publish_warning", {})
    badge = custom_badge.strip() or spec.get("badge") or "Cảnh báo"
    message = custom_message.strip() or spec.get("message") or "Hoàn tất kèm cảnh báo cần lưu ý."
    scope = custom_scope.strip() or spec.get("scope") or "job"
    return ChannelWarning(
        code=clean_code or "publish_warning",
        badge=badge,
        message=message,
        scope="channel" if scope == "channel" else "job",
    )


@dataclass
class PublishChannelResult:
    channel: SocialChannel
    ok: bool
    detail: str
    video_link: str = ""
    error_code: str = ""
    warnings: list[ChannelWarning] = field(default_factory=list)
    cleared_warning_codes: list[str] = field(default_factory=list)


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
        profile_persona: dict[str, Any] | None = None
        if hasattr(prov, "get_persona"):
            try:
                profile_persona = prov.get_persona(profile_id)
            except Exception as exc:
                logger.warning("Không thể đọc persona cho profile %s: %s", profile_id, exc)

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
                    persona=profile_persona,
                    enable_warmup=bool((profile_persona or {}).get("warmup_enabled", True)),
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
                        thumb_applied = res_obj.get("thumbnail_applied")
                        thumb_warn_code = str(res_obj.get("thumbnail_warning_code") or "").strip()
                        thumb_note = str(res_obj.get("thumbnail_note") or "").strip()
                        detail_msg = f"Thành công ({vis})" + (" [Dry-run]" if request.dry_run else "")
                        yt_warnings: list[ChannelWarning] = []
                        yt_cleared: list[str] = []

                        if thumb_applied is True:
                            yt_cleared.append("yt_thumb_phone_verify")
                        elif thumb_warn_code or thumb_note:
                            w_obj = build_channel_warning(thumb_warn_code, thumb_note)
                            yt_warnings.append(w_obj)
                            note_text = thumb_note or w_obj.message
                            _emit(f"[Đăng Bài] ⚠ ({yt_ch.display_name}) {note_text}")
                            detail_msg += f" · ⚠ {note_text}"

                        for raw_w in (res_obj.get("warnings") or []):
                            if isinstance(raw_w, dict):
                                yt_warnings.append(ChannelWarning.from_dict(raw_w))

                        out.append(
                            PublishChannelResult(
                                channel=yt_ch,
                                ok=True,
                                detail=detail_msg,
                                video_link=link,
                                warnings=yt_warnings,
                                cleared_warning_codes=yt_cleared,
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
                        tt_warnings = [
                            ChannelWarning.from_dict(raw_w)
                            for raw_w in (res_obj.get("warnings") or [])
                            if isinstance(raw_w, dict)
                        ]
                        out.append(
                            PublishChannelResult(
                                channel=tt_ch,
                                ok=True,
                                detail=f"Thành công ({vis})" + (" [Dry-run]" if request.dry_run else ""),
                                warnings=tt_warnings,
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
