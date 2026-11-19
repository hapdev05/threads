"""Unified Multi-Platform Video Uploader (YouTube Studio & TikTok Studio).

================================================================================
1. MÔ TẢ TỔNG QUAN
================================================================================
Script điều phối trung tâm cho phép đăng video lên một nền tảng (`youtube` hoặc
`tiktok`) hoặc đồng thời cả hai nền tảng (`["youtube", "tiktok"]`) chỉ từ một
bộ tham số đầu vào chung (`UnifiedPostConfig`).

================================================================================
2. TÍNH NĂNG & QUY TẮC ÁNH XẠ (`UnifiedPostConfig`)
================================================================================
- Tham số đầu vào chung:
  + `video_path` (str, bắt buộc): Đường dẫn file video.
  + `title` (str, bắt buộc): Tiêu đề chung.
  + `description` (str): Mô tả chi tiết (dùng cho YouTube).
  + `thumbnail_path` (str | None): Ảnh thu nhỏ / ảnh bìa chung cho cả 2 sàn.
  + `keywords` (list[str]): Danh sách từ khóa (tự chuẩn hóa tag & `#hashtag`).
  + `publish_at` (str | None): Thời gian công khai chuẩn ISO 8601
    (vd: "2026-11-20T18:30:00+07:00"), hoặc `null` để đăng ngay lập tức.
  + `targets` (list[str]): Nền tảng đích ("youtube", "tiktok").
  + `youtube_channel_id` (str | None): Bắt buộc nếu `targets` có `"youtube"`.
  + `youtube_overrides` / `tiktok_overrides` (dict): Ghi đè tham số riêng từng sàn.
  + `dry_run` (bool, mặc định False): Điền toàn bộ form nhưng không bấm nút đăng thật.

- Quy tắc ánh xạ & mặc định tự động:
  + YouTube (`map_to_youtube`):
    * `title` = `title` + `#hashtag` từ `keywords` (tự giới hạn <= 100 ký tự).
    * `description` = `description` chung; `tags` = `keywords` (bỏ `#`).
    * `thumbnail_path` = `thumbnail_path` chung.
    * Mặc định: `playlists = []`, `made_for_kids = False`, `visibility = "PUBLIC"`
      (hoặc `"SCHEDULE"` nếu có `publish_at`).
  + TikTok (`map_to_tiktok`):
    * `description` = `title` chung + `#hashtag` từ `keywords` (không dùng `description` chung).
    * `cover_path` = `thumbnail_path` chung; `location = None`.
    * Mặc định: `visibility = "EVERYONE"`, `turn_on_auto_content_check = True`,
      `music_copyright_check = True`, `content_check_lite = True`; nếu có `publish_at`
      thì tự làm tròn phút theo bước 5 phút.

- An toàn & Cô lập lỗi (`run_multi_upload`):
  + Kiểm tra file tồn tại & `publish_at` hợp lệ trước khi mở Chrome (fail-fast).
  + Dùng chung 1 `BrowserContext`, mở mỗi nền tảng trên 1 tab riêng trong `try/except`
    độc lập để lỗi ở một sàn không làm gián đoạn sàn còn lại.

================================================================================
3. HƯỚNG DẪN SỬ DỤNG CHI TIẾT
================================================================================
Cách 1 — Chạy thử (dry-run) cho cả 2 nền tảng:
  python3 uploaders/multi_uploader.py \\
    --config uploaders/example_multi_config.json \\
    --dry-run

Cách 2 — Chỉ định nền tảng muốn đăng qua CLI:
  python3 uploaders/multi_uploader.py \\
    --config uploaders/example_multi_config.json \\
    --targets tiktok

Cách 3 — Đăng thật với Chrome profile đã đăng nhập sẵn:
  python3 uploaders/multi_uploader.py \\
    --config uploaders/example_multi_config.json \\
    --user-data-dir ./chrome_profile

Cách 4 — Kết nối vào Chrome đang mở sẵn qua CDP (--remote-debugging-port=9222):
  python3 uploaders/multi_uploader.py \\
    --config uploaders/example_multi_config.json \\
    --cdp-url http://localhost:9222
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from playwright.sync_api import BrowserContext, sync_playwright

try:
    from uploaders.tiktok_uploader import TikTokUploadConfig, upload_tiktok_video
    from uploaders.youtube_uploader import UploadConfig, upload_youtube_video
except ImportError:
    from tiktok_uploader import TikTokUploadConfig, upload_tiktok_video
    from youtube_uploader import UploadConfig, upload_youtube_video

VALID_TARGETS = ("youtube", "tiktok")
YOUTUBE_TITLE_MAX_LEN = 100


@dataclass
class UnifiedPostConfig:
    """Canonical input parameters shared across YouTube and TikTok."""

    video_path: str
    title: str
    description: str = ""
    thumbnail_path: Optional[str] = None
    keywords: list[str] = field(default_factory=list)
    publish_at: Optional[str] = None            # ISO 8601, e.g. "2026-11-20T18:30:00+07:00" or None for Now

    targets: list[str] = field(default_factory=lambda: ["youtube", "tiktok"])
    youtube_channel_id: Optional[str] = None
    youtube_channel_handle: Optional[str] = None
    youtube_channel_name: Optional[str] = None

    # Visibility: "PUBLIC" | "PRIVATE" | "UNLISTED"
    visibility: str = "PUBLIC"

    # Optional per-platform overrides
    youtube_overrides: dict[str, Any] = field(default_factory=dict)
    tiktok_overrides: dict[str, Any] = field(default_factory=dict)

    dry_run: bool = False

    # Human-like behavior controls
    persona: Optional[dict[str, Any]] = None
    enable_humanize: bool = True
    enable_warmup: bool = True


def _normalize_keywords(keywords: list[str]) -> tuple[list[str], list[str]]:
    """Return (plain_tags, hashtags) from raw keywords."""
    plain_tags: list[str] = []
    hashtags: list[str] = []
    for raw in keywords:
        cleaned = raw.strip().lstrip("#")
        if not cleaned:
            continue
        plain_tags.append(cleaned)
        hashtags.append(f"#{cleaned.replace(' ', '')}")
    return plain_tags, hashtags


def _append_hashtags(base_text: str, hashtags: list[str], max_len: Optional[int] = None) -> str:
    """Append hashtags to base_text without exceeding max_len or splitting a tag."""
    text = base_text.strip()
    if max_len is not None and len(text) > max_len:
        text = text[:max_len].rstrip()

    for tag in hashtags:
        candidate = f"{text} {tag}".strip() if text else tag
        if max_len is not None and len(candidate) > max_len:
            break
        text = candidate
    return text


TIKTOK_MIN_SCHEDULE_MINUTES = 15
TIKTOK_MAX_SCHEDULE_DAYS = 10


def _parse_publish_at(publish_at: Optional[str]) -> Optional[datetime]:
    """Parse ISO 8601 publish_at string, attach local tz if naive, and validate it is in the future."""
    if not publish_at:
        return None
    dt = datetime.fromisoformat(publish_at.strip())
    if dt.tzinfo is None:
        local_tz = datetime.now().astimezone().tzinfo
        dt = dt.replace(tzinfo=local_tz)
    now = datetime.now(dt.tzinfo)
    if dt <= now:
        raise ValueError(f"publish_at ({publish_at}) must be in the future.")
    return dt


def _round_up_5min(dt: datetime) -> datetime:
    """Round datetime up to the nearest 5-minute step (keeps exact multiples unchanged)."""
    rem = dt.minute % 5
    if rem == 0 and dt.second == 0 and dt.microsecond == 0:
        return dt
    add_mins = (5 - rem) if rem != 0 else 0
    if add_mins == 0 and (dt.second > 0 or dt.microsecond > 0):
        add_mins = 5
    return (dt + timedelta(minutes=add_mins)).replace(second=0, microsecond=0)


def _format_gmt_offset(dt: datetime) -> Optional[str]:
    """Format tzinfo offset as 'GMT+0700' for YouTube timezone dropdown matching."""
    offset = dt.utcoffset()
    if offset is None:
        return None
    total_minutes = int(offset.total_seconds() // 60)
    sign = "+" if total_minutes >= 0 else "-"
    hours, minutes = divmod(abs(total_minutes), 60)
    return f"GMT{sign}{hours:02d}{minutes:02d}"


def validate_unified_config(cfg: UnifiedPostConfig) -> None:
    """Fail-fast validation before launching Chromium."""
    if not cfg.targets:
        raise ValueError("targets must contain at least one platform ('youtube' or 'tiktok').")
    for target in cfg.targets:
        if target not in VALID_TARGETS:
            raise ValueError(f"Unsupported target '{target}'. Expected one of {VALID_TARGETS}.")

    video = Path(cfg.video_path).expanduser()
    if not video.is_file():
        raise FileNotFoundError(f"Video file not found: {video}")

    if cfg.thumbnail_path:
        thumb = Path(cfg.thumbnail_path).expanduser()
        if not thumb.is_file():
            raise FileNotFoundError(f"Thumbnail file not found: {thumb}")

    if "youtube" in cfg.targets and not cfg.youtube_channel_id:
        raise ValueError("youtube_channel_id is required when 'youtube' is in targets.")

    dt = _parse_publish_at(cfg.publish_at)
    if dt and "tiktok" in cfg.targets:
        now = datetime.now(dt.tzinfo)
        if dt < now + timedelta(minutes=TIKTOK_MIN_SCHEDULE_MINUTES):
            raise ValueError(
                f"Thời gian hẹn đăng TikTok phải cách hiện tại ít nhất {TIKTOK_MIN_SCHEDULE_MINUTES} phút."
            )
        if dt > now + timedelta(days=TIKTOK_MAX_SCHEDULE_DAYS):
            raise ValueError(
                f"TikTok chỉ hỗ trợ hẹn đăng tối đa {TIKTOK_MAX_SCHEDULE_DAYS} ngày."
            )


def map_to_youtube(cfg: UnifiedPostConfig) -> UploadConfig:
    """Map UnifiedPostConfig into YouTube UploadConfig with required defaults."""
    plain_tags, hashtags = _normalize_keywords(cfg.keywords)
    yt_title = _append_hashtags(cfg.title, hashtags, max_len=YOUTUBE_TITLE_MAX_LEN)
    dt = _parse_publish_at(cfg.publish_at)

    vis = (cfg.visibility or "PUBLIC").strip().upper()
    if dt:
        yt_visibility = "SCHEDULE"
    elif vis in ("PRIVATE", "UNLISTED", "PUBLIC"):
        yt_visibility = vis
    else:
        yt_visibility = "PUBLIC"

    kwargs: dict[str, Any] = {
        "channel_id": cfg.youtube_channel_id or "",
        "video_path": cfg.video_path,
        "channel_handle": cfg.youtube_channel_handle,
        "channel_name": cfg.youtube_channel_name,
        "title": yt_title,
        "description": cfg.description,
        "thumbnail_path": cfg.thumbnail_path,
        "playlists": [],
        "made_for_kids": False,
        "tags": plain_tags,
        "visibility": yt_visibility,
        "schedule_date": dt.strftime("%Y-%m-%d") if dt else None,
        "schedule_time": dt.strftime("%H:%M") if dt else None,
        "schedule_timezone": _format_gmt_offset(dt) if dt else None,
        "dry_run": cfg.dry_run,
        "persona": cfg.persona,
        "enable_humanize": cfg.enable_humanize,
        "enable_warmup": cfg.enable_warmup,
    }
    kwargs.update(cfg.youtube_overrides)
    return UploadConfig(**kwargs)


def map_to_tiktok(cfg: UnifiedPostConfig) -> TikTokUploadConfig:
    """Map UnifiedPostConfig into TikTokUploadConfig with required defaults."""
    _, hashtags = _normalize_keywords(cfg.keywords)
    tt_caption = _append_hashtags(cfg.title, hashtags)
    dt = _parse_publish_at(cfg.publish_at)

    tt_date = None
    tt_time = None
    if dt:
        tt_dt = _round_up_5min(dt)
        tt_date = tt_dt.strftime("%Y-%m-%d")
        tt_time = tt_dt.strftime("%H:%M")

    vis = (cfg.visibility or "PUBLIC").strip().upper()
    tt_visibility_map = {
        "PUBLIC": "EVERYONE",
        "EVERYONE": "EVERYONE",
        "PRIVATE": "ONLY_YOU",
        "ONLY_YOU": "ONLY_YOU",
        "UNLISTED": "FRIENDS",
        "FRIENDS": "FRIENDS",
    }
    tt_visibility = tt_visibility_map.get(vis, "EVERYONE")

    kwargs: dict[str, Any] = {
        "video_path": cfg.video_path,
        "discard_existing_draft": True,
        "turn_on_auto_content_check": True,
        "description": tt_caption,
        "cover_path": cfg.thumbnail_path,
        "location": None,
        "schedule": bool(dt),
        "schedule_date": tt_date,
        "schedule_time": tt_time,
        "visibility": tt_visibility,
        "music_copyright_check": True,
        "content_check_lite": True,
        "dry_run": cfg.dry_run,
        "persona": cfg.persona,
        "enable_humanize": cfg.enable_humanize,
        "enable_warmup": cfg.enable_warmup,
    }
    kwargs.update(cfg.tiktok_overrides)
    return TikTokUploadConfig(**kwargs)


def run_multi_upload_in_context(context: BrowserContext, cfg: UnifiedPostConfig) -> dict[str, Any]:
    """Run upload across requested platforms inside an existing Playwright BrowserContext."""
    validate_unified_config(cfg)
    results: dict[str, Any] = {}
    for target in cfg.targets:
        page = context.new_page()
        try:
            if target == "youtube":
                yt_cfg = map_to_youtube(cfg)
                res = upload_youtube_video(page, yt_cfg)
            else:
                tt_cfg = map_to_tiktok(cfg)
                res = upload_tiktok_video(page, tt_cfg)
            results[target] = {"ok": True, "result": asdict(res)}
        except Exception as exc:
            results[target] = {"ok": False, "error": str(exc)}
        finally:
            try:
                page.close()
            except Exception:
                pass
    return results


def run_multi_upload(
    cfg: UnifiedPostConfig,
    user_data_dir: str = "./chrome_profile",
    cdp_url: Optional[str] = None,
    headless: bool = False,
) -> dict[str, Any]:
    """Run upload across requested platforms with fault isolation per target."""
    validate_unified_config(cfg)

    with sync_playwright() as p:
        if cdp_url:
            browser = p.chromium.connect_over_cdp(cdp_url, no_defaults=True)
            context = browser.contexts[0]
            close_context = False
        else:
            context = p.chromium.launch_persistent_context(
                user_data_dir=user_data_dir,
                headless=headless,
                channel="chrome",
            )
            close_context = True

        try:
            return run_multi_upload_in_context(context, cfg)
        finally:
            if close_context:
                context.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload a video to YouTube and/or TikTok.")
    parser.add_argument("--config", required=True, help="Path to JSON UnifiedPostConfig file.")
    parser.add_argument("--targets", nargs="+", choices=VALID_TARGETS, help="Override targets (youtube tiktok).")
    parser.add_argument("--user-data-dir", default="./chrome_profile", help="Playwright persistent profile directory.")
    parser.add_argument("--cdp-url", default=None, help="Optional Chrome DevTools CDP URL (e.g. http://localhost:9222).")
    parser.add_argument("--headless", action="store_true", help="Run browser in headless mode.")
    parser.add_argument("--dry-run", action="store_true", help="Fill all fields without clicking final Post/Save.")
    args = parser.parse_args()

    raw = json.loads(Path(args.config).read_text(encoding="utf-8"))
    if args.targets:
        raw["targets"] = args.targets
    if args.dry_run:
        raw["dry_run"] = True

    cfg = UnifiedPostConfig(**raw)
    results = run_multi_upload(
        cfg,
        user_data_dir=args.user_data_dir,
        cdp_url=args.cdp_url,
        headless=args.headless,
    )
    print(json.dumps(results, ensure_ascii=False, indent=2))

    if not any(item["ok"] for item in results.values()):
        sys.exit(1)


if __name__ == "__main__":
    main()
