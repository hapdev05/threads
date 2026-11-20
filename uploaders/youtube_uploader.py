"""YouTube Studio Automated Video Uploader (Playwright, hỗ trợ đa ngôn ngữ VI/EN).

================================================================================
1. MÔ TẢ TỔNG QUAN
================================================================================
Script tự động hóa toàn bộ quy trình đăng video lên YouTube Studio thông qua
Playwright. Tất cả selector đều sử dụng ID, `name`, `test-id` và cấu trúc
Polymer Web Component ổn định, giúp chạy chính xác trên cả giao diện tiếng Việt
lẫn tiếng Anh mà không phụ thuộc vào nhãn văn bản.

================================================================================
2. TÍNH NĂNG & CÁC THAM SỐ HỖ TRỢ (`UploadConfig`)
================================================================================
- Khởi tạo & File:
  + `channel_id` (str, bắt buộc): ID kênh YouTube (vd: "UCcsIJZX8rKdQNdU1mm6NN9Q").
  + `video_path` (str, bắt buộc): Đường dẫn tới file video cần upload.
- Thông tin cơ bản (Details):
  + `title` (str | None): Tiêu đề video (tối đa 100 ký tự trên YouTube).
  + `description` (str | None): Mô tả chi tiết video.
  + `thumbnail_path` (str | None): Ảnh thumbnail tùy chỉnh (hỗ trợ cả Shorts lẫn video dài nếu kênh đã bật tính năng).
  + `playlists` (list[str]): Danh sách tên playlist cần tích chọn.
  + `made_for_kids` (bool, mặc định False): Nội dung dành cho trẻ em hay không.
  + `age_restricted` (bool | None): Giới hạn độ tuổi 18+.
- Cấu hình nâng cao (SHOW MORE):
  + `paid_promotion` (bool | None): Video có chứa nội dung quảng cáo trả tiền.
  + `altered_content` (bool | None): Nội dung có sử dụng AI / chỉnh sửa tổng hợp.
  + `auto_chapters`, `featured_places`, `auto_concepts` (bool | None).
  + `tags` (list[str]): Danh sách thẻ từ khóa (không kèm dấu `#`).
  + `video_language`, `title_desc_language` (str | None): Mã BCP-47 (vd: "vi", "en", "zxx").
  + `caption_certification` (str | None): `test-id` chứng nhận phụ đề.
  + `recorded_date` (str | None): Ngày quay (vd: "Nov 20, 2026").
  + `video_location` (str | None): Địa điểm quay (tự chọn gợi ý đầu tiên).
  + `license` (str | None): "VIDEO_LICENSE_STANDARD" | "VIDEO_LICENSE_CREATIVE_COMMONS".
  + `allow_embedding`, `notify_subscribers` (bool | None).
  + `shorts_remixing` (str | None): "REMIX_SOURCE_OPTION_OPT_IN" |
    "REMIX_SOURCE_OPTION_VISUAL_OPT_OUT_AND_PERFORM_ACTIONS".
  + `category` (str | None): `test-id` danh mục (vd: "CREATOR_VIDEO_CATEGORY_PEOPLE").
  + `comments_state`, `comment_moderation`, `allowed_commenters`, `comment_sort`, `show_likes`.
- Chế độ hiển thị & Lịch đăng (Visibility):
  + `visibility` (str, mặc định "PRIVATE"): "PRIVATE" | "UNLISTED" | "PUBLIC" | "SCHEDULE".
  + `schedule_date` (str | None): Ngày hẹn giờ (vd: "Nov 20, 2026").
  + `schedule_time` (str | None): Giờ hẹn giờ (vd: "18:30").
  + `schedule_timezone` (str | None): Index `test-id` ("0".."83") hoặc chuỗi ("GMT+0700").
  + `dry_run` (bool, mặc định False): True để điền toàn bộ form nhưng không bấm Save/Publish.
- Kết quả trả về (`UploadResult`): `video_link`, `original_filename`, `visibility`, `thumbnail_applied`, `thumbnail_note`.

================================================================================
3. HƯỚNG DẪN SỬ DỤNG CHI TIẾT
================================================================================
Cách 1 — Chạy qua CLI với profile Chrome riêng (lần đầu đăng nhập Google thủ công):
  python3 uploaders/youtube_uploader.py \\
    --config uploaders/example_config.json \\
    --user-data-dir ./chrome_profile

Cách 2 — Kết nối vào Chrome đang mở sẵn qua CDP (--remote-debugging-port=9222):
  python3 uploaders/youtube_uploader.py \\
    --config uploaders/example_config.json \\
    --cdp-url http://localhost:9222

Cách 3 — Import trực tiếp trong Python:
  from uploaders.youtube_uploader import UploadConfig, upload_youtube_video
  # Gọi upload_youtube_video(page, UploadConfig(...)) với Playwright `page` đã có session.

Tùy chọn CLI:
  --config         Đường dẫn file JSON chứa UploadConfig (bắt buộc).
  --user-data-dir  Thư mục lưu session Chrome (mặc định: ./chrome_profile).
  --cdp-url        URL debug của Chrome đang chạy (bỏ qua --user-data-dir nếu dùng).
  --headless       Chạy ẩn trình duyệt (chỉ dùng khi đã có sẵn session đăng nhập).

================================================================================
4. LƯU Ý VẬN HÀNH
================================================================================
- YouTube Studio Web hỗ trợ upload custom thumbnail cho cả video dài và Shorts; tuy nhiên
  kênh cần mở khóa Intermediate features (xác minh SĐT). Script sẽ đợi YouTube tải và gắn
  xong thumbnail trước khi chuyển bước, đồng thời phát hiện nếu kênh bị khóa tính năng này.
- Khi kênh đạt giới hạn tải lên hằng ngày (`.error-short` / `.error-details`), script tự
  động bấm đóng `ytcp-uploads-dialog` để dọn sạch phiên trình duyệt rồi raise `RuntimeError`
  ngay lập tức để tầng dịch vụ phân loại `quota_exceeded`.
- Không chạy đồng thời 2 tiến trình dùng chung 1 thư mục `--user-data-dir`.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from playwright.sync_api import Locator, Page, sync_playwright

try:
    from uploaders.human_actor import HumanActor
except ImportError:
    from human_actor import HumanActor


@dataclass
class UploadConfig:
    """All configurable parameters for uploading a video to YouTube Studio."""

    channel_id: str
    video_path: str
    channel_handle: Optional[str] = None
    channel_name: Optional[str] = None

    # Basic details
    title: Optional[str] = None
    description: Optional[str] = None
    thumbnail_path: Optional[str] = None
    playlists: list[str] = field(default_factory=list)
    made_for_kids: bool = False
    age_restricted: Optional[bool] = None

    # SHOW MORE -> Paid promotion & AI
    paid_promotion: Optional[bool] = None
    altered_content: Optional[bool] = None

    # SHOW MORE -> Automatic features
    auto_chapters: Optional[bool] = None
    featured_places: Optional[bool] = None
    auto_concepts: Optional[bool] = None

    # SHOW MORE -> Tags & Languages
    tags: list[str] = field(default_factory=list)
    video_language: Optional[str] = None          # BCP-47 test-id, e.g. "vi", "en", "zxx"
    caption_certification: Optional[str] = None   # e.g. "VIDEO_UNCAPTIONED_REASON_UNNECESSARY_OR_NOT_SET"
    title_desc_language: Optional[str] = None     # BCP-47 test-id, e.g. "vi", "en"

    # SHOW MORE -> Recording date & location
    recorded_date: Optional[str] = None           # Formatted per Studio locale, e.g. "Nov 17, 2026"
    video_location: Optional[str] = None

    # SHOW MORE -> License, embedding, notifications, remixing, category
    license: Optional[str] = None                 # "VIDEO_LICENSE_STANDARD" | "VIDEO_LICENSE_CREATIVE_COMMONS"
    allow_embedding: Optional[bool] = None
    notify_subscribers: Optional[bool] = None
    shorts_remixing: Optional[str] = None         # "REMIX_SOURCE_OPTION_OPT_IN" | "REMIX_SOURCE_OPTION_VISUAL_OPT_OUT_AND_PERFORM_ACTIONS"
    category: Optional[str] = None                # e.g. "CREATOR_VIDEO_CATEGORY_MUSIC"

    # SHOW MORE -> Comments & ratings
    comments_state: Optional[str] = None          # "COMMENTS_ENABLEMENT_STATE_ON" | "..._PAUSED" | "..._OFF"
    comment_moderation: Optional[str] = None      # "COMMENTS_MODERATION_TYPE_ALLOW_ALL" | "..._AUTOMOD" | "..._AUTOMOD_HOLD_MORE" | "..._HOLD_ALL"
    allowed_commenters: Optional[str] = None      # "ALLOWED_COMMENTER_MODE_ANYONE" | "..._SUBSCRIBERS_MEMBERS_APPROVED_USERS"
    comment_sort: Optional[str] = None            # "VIDEO_COMMENT_SORT_ORDER_TOP" | "..._LATEST"
    show_likes: Optional[bool] = None

    # Visibility & Schedule
    visibility: str = "PRIVATE"                   # "PRIVATE" | "UNLISTED" | "PUBLIC" | "SCHEDULE"
    schedule_date: Optional[str] = None           # e.g. "Nov 20, 2026" or "20/11/2026"
    schedule_time: Optional[str] = None           # e.g. "18:00" or "6:00 PM"
    schedule_timezone: Optional[str] = None       # test-id index ("0".."83") or substring e.g. "GMT+0700"
    dry_run: bool = False

    # Human-like behavior controls
    persona: Optional[dict[str, Any]] = None
    enable_humanize: bool = True
    enable_warmup: bool = True


@dataclass
class UploadResult:
    """Metadata extracted from YouTube Studio after upload/save."""

    video_link: str
    original_filename: str
    visibility: str
    thumbnail_applied: Optional[bool] = None
    thumbnail_note: str = ""
    thumbnail_warning_code: str = ""


def _click_radio(scope: Locator | Page, selector: str, actor: Optional[HumanActor] = None) -> None:
    """Scroll to a Polymer radio button and click it until checked."""
    radio = scope.locator(selector).first
    radio.scroll_into_view_if_needed()
    radio.wait_for(state="visible")
    if radio.get_attribute("aria-checked") != "true":
        if actor is not None:
            actor.click(radio, ensure_visible=False)
        else:
            radio.click()


def _set_checkbox(scope: Locator | Page, selector: str, checked: Optional[bool]) -> None:
    """Set a ytcp-checkbox-lit / ytcp-form-checkbox `#checkbox` to the desired state."""
    if checked is None:
        return
    box = scope.locator(selector).first
    box.scroll_into_view_if_needed()
    box.wait_for(state="visible")
    is_checked = box.get_attribute("aria-checked") == "true"
    if is_checked != checked:
        box.click()


def _select_dropdown_by_testid(page: Page, trigger_selector: str, test_id: Optional[str]) -> None:
    """Open a ytcp dropdown trigger and pick an option by its language-independent `test-id`."""
    if not test_id:
        return
    trigger = page.locator(trigger_selector).first
    trigger.scroll_into_view_if_needed()
    trigger.wait_for(state="visible")
    trigger.click()

    option = page.locator(f'tp-yt-paper-dialog tp-yt-paper-item[test-id="{test_id}"]').last
    option.wait_for(state="visible")
    option.scroll_into_view_if_needed()
    option.click()


def _fill_contenteditable(
    scope: Locator,
    selector: str,
    value: Optional[str],
    actor: Optional[HumanActor] = None,
) -> None:
    """Replace text inside a YouTube Studio contenteditable textbox without triggering Escape close."""
    if value is None:
        return
    box = scope.locator(selector).first
    box.scroll_into_view_if_needed()
    box.wait_for(state="visible")
    if actor is not None:
        actor.type_text(box, value, clear_first=True, is_contenteditable=True)
        actor.think_pause(0.25, 0.65)
    else:
        box.click()
        box.press("ControlOrMeta+a")
        box.press("Backspace")
        box.fill(value)
    # Blur textbox & click dialog header edge to close any `#hashtag` suggestion popup safely (never press Escape!)
    box.evaluate("el => el.blur()")
    header = scope.locator(".header").first
    if header.count() > 0 and header.is_visible():
        header.click(position={"x": 24, "y": 16})


def _select_playlists(page: Page, dialog: Locator, playlists: list[str]) -> None:
    """Open the playlist selector and check each requested playlist by name."""
    if not playlists:
        return
    trigger = dialog.locator("ytcp-video-metadata-playlists ytcp-dropdown-trigger div[role='button']").first
    trigger.scroll_into_view_if_needed()
    trigger.click()

    pl_dialog = page.locator("ytcp-playlist-dialog")
    pl_dialog.wait_for(state="visible")
    for name in playlists:
        item = pl_dialog.locator("ytcp-checkbox-group#checkbox-group label", has_text=name).first
        if item.count() > 0:
            checkbox = item.locator("..").locator("#checkbox").first
            if checkbox.get_attribute("aria-checked") != "true":
                checkbox.click()

    pl_dialog.locator("ytcp-button.done-button button").click()
    pl_dialog.wait_for(state="hidden")


def _fill_tags(dialog: Locator, tags: list[str]) -> None:
    """Add keyword tags into `#tags-container input#text-input`."""
    if not tags:
        return
    tag_input = dialog.locator("#tags-container input#text-input").first
    tag_input.scroll_into_view_if_needed()
    tag_input.wait_for(state="visible")
    for tag in tags:
        tag_input.fill(tag)
        tag_input.press("Enter")


def _set_recorded_date(page: Page, dialog: Locator, date_str: Optional[str]) -> None:
    """Set recording date via `ytcp-date-picker`."""
    if not date_str:
        return
    trigger = dialog.locator("#recorded-date ytcp-dropdown-trigger div[role='button']").first
    trigger.scroll_into_view_if_needed()
    trigger.click()

    date_input = page.locator("ytcp-date-picker tp-yt-paper-input#textbox input").last
    date_input.wait_for(state="visible")
    date_input.fill(date_str)
    date_input.press("Enter")


def _set_video_location(dialog: Locator, location: Optional[str]) -> None:
    """Type video location and pick the first autocomplete suggestion."""
    if not location:
        return
    loc_input = dialog.locator("#location input[type='text']").first
    loc_input.scroll_into_view_if_needed()
    loc_input.fill(location)

    first_result = dialog.locator("#location #search-results tp-yt-paper-item").first
    first_result.wait_for(state="visible", timeout=5000)
    first_result.click()


def _has_advanced_settings(cfg: UploadConfig) -> bool:
    """Return True if any field inside SHOW MORE needs to be configured."""
    return bool(
        cfg.tags
        or any(
            val is not None
            for val in (
                cfg.paid_promotion,
                cfg.altered_content,
                cfg.auto_chapters,
                cfg.featured_places,
                cfg.auto_concepts,
                cfg.video_language,
                cfg.caption_certification,
                cfg.title_desc_language,
                cfg.recorded_date,
                cfg.video_location,
                cfg.license,
                cfg.allow_embedding,
                cfg.notify_subscribers,
                cfg.shorts_remixing,
                cfg.category,
                cfg.comments_state,
                cfg.comment_moderation,
                cfg.allowed_commenters,
                cfg.comment_sort,
                cfg.show_likes,
            )
        )
    )


def _read_video_info(page: Page, dialog: Locator, fallback_filename: str) -> tuple[str, str]:
    """Non-blocking read of video URL and filename across legacy and unified Studio UIs."""
    video_link = ""
    link_loc = page.locator(
        'ytcp-uploads-dialog ytcp-video-info a#video-link, '
        'ytcp-uploads-dialog ytcp-video-info a[href*="youtu"], '
        'ytcp-video-share-dialog a[href*="youtu"]'
    ).first
    if link_loc.count() > 0:
        video_link = (link_loc.get_attribute("href") or "").strip()

    if not video_link:
        vi_box = dialog.locator("ytcp-video-info").first
        if vi_box.count() > 0:
            vi_text = vi_box.inner_text()
            m = re.search(r"https?://(?:www\.)?(?:youtube\.com|youtu\.be)/\S+", vi_text)
            if m:
                video_link = m.group(0).strip()

    fname_loc = dialog.locator("ytcp-video-info #original-filename").first
    original_filename = fname_loc.inner_text().strip() if fname_loc.count() > 0 else fallback_filename
    return video_link, original_filename or fallback_filename


def _close_upload_dialog_cleanly(page: Page, dialog: Locator) -> None:
    """Best-effort close of ytcp-uploads-dialog so the browser session stays clean after a quota error."""
    try:
        close_icon = dialog.locator(
            '#close-button button, ytcp-icon-button#close-button, button[aria-label="Close"], button[aria-label="Đóng"]'
        ).first
        if close_icon.count() > 0 and close_icon.is_visible():
            close_icon.click(timeout=2000)
            page.wait_for_timeout(400)
            confirm_cancel = page.locator(
                "ytcp-confirmation-dialog #confirm-button button, tp-yt-paper-dialog:visible #confirm-button button"
            ).first
            if confirm_cancel.count() > 0 and confirm_cancel.is_visible():
                confirm_cancel.click(timeout=2000)
    except Exception:
        pass


def _check_upload_error(page: Page, dialog: Locator) -> None:
    """Raise RuntimeError immediately if YouTube Studio reports a blocking upload error (e.g. daily limit)."""
    err_short_loc = dialog.locator(".error-short").first
    if err_short_loc.count() > 0 and err_short_loc.is_visible():
        short_txt = err_short_loc.inner_text().strip()
        if short_txt:
            details_loc = dialog.locator(".error-details").first
            details_txt = details_loc.inner_text().strip() if details_loc.count() > 0 and details_loc.is_visible() else ""
            msg = f"{short_txt} — {details_txt}" if details_txt else short_txt
            _close_upload_dialog_cleanly(page, dialog)
            raise RuntimeError(msg)


def _wait_upload_initialized(page: Page, dialog: Locator, fallback_filename: str) -> tuple[str, str]:
    """Wait briefly for YouTube to allocate the video link or surface a daily-limit/blocking error."""
    for _ in range(24):  # up to 12s
        _check_upload_error(page, dialog)
        video_link, original_filename = _read_video_info(page, dialog, fallback_filename)
        if video_link:
            return video_link, original_filename
        page.wait_for_timeout(500)
    _check_upload_error(page, dialog)
    return _read_video_info(page, dialog, fallback_filename)


def _configure_advanced_section(page: Page, dialog: Locator, cfg: UploadConfig) -> None:
    """Expand SHOW MORE and apply all advanced metadata settings."""
    if not _has_advanced_settings(cfg):
        return
    toggle_btn = dialog.locator("ytcp-video-metadata-editor #toggle-button button").first
    toggle_btn.scroll_into_view_if_needed()
    toggle_btn.click()
    dialog.locator("#tags-container input#text-input, ytcp-video-metadata-editor-advanced").first.wait_for(state="visible")

    if cfg.paid_promotion is not None:
        name = "VIDEO_PAID_PRODUCT_PLACEMENT_NOTIFY" if cfg.paid_promotion else "VIDEO_PAID_PRODUCT_PLACEMENT_NO"
        _click_radio(dialog, f'ytcp-paid-product-placement-select tp-yt-paper-radio-button[name="{name}"]')

    if cfg.altered_content is not None:
        name = "VIDEO_HAS_ALTERED_CONTENT_YES" if cfg.altered_content else "VIDEO_HAS_ALTERED_CONTENT_NO"
        _click_radio(dialog, f'#altered-content tp-yt-paper-radio-button[name="{name}"]')

    _set_checkbox(dialog, "ytcp-video-metadata-editor-advanced ytcp-form-checkbox:nth-of-type(1) #checkbox", cfg.auto_chapters)
    _set_checkbox(dialog, "ytcp-checkbox-lit#has-autoplaces-mentioned-checkbox #checkbox", cfg.featured_places)
    _set_checkbox(dialog, "ytcp-video-metadata-editor-advanced ytcp-form-checkbox:nth-of-type(2) #checkbox", cfg.auto_concepts)

    _fill_tags(dialog, cfg.tags)

    _select_dropdown_by_testid(page, "#language-input ytcp-dropdown-trigger div[role='button']", cfg.video_language)
    _select_dropdown_by_testid(page, "#uncaptioned-reason ytcp-dropdown-trigger div[role='button']", cfg.caption_certification)
    _select_dropdown_by_testid(
        page,
        "#language-subtitles-cc ytcp-form-language-input:nth-of-type(2) ytcp-dropdown-trigger div[role='button']",
        cfg.title_desc_language,
    )

    _set_recorded_date(page, dialog, cfg.recorded_date)
    _set_video_location(dialog, cfg.video_location)

    _select_dropdown_by_testid(page, "#license ytcp-dropdown-trigger div[role='button']", cfg.license)
    _set_checkbox(dialog, "ytcp-form-checkbox#allow-embed #checkbox", cfg.allow_embedding)
    _set_checkbox(dialog, "ytcp-checkbox-lit#notify-subscribers #checkbox", cfg.notify_subscribers)

    if cfg.shorts_remixing:
        _click_radio(dialog, f'ytcp-video-metadata-remix-settings tp-yt-paper-radio-button[name="{cfg.shorts_remixing}"]')

    _select_dropdown_by_testid(page, "#category ytcp-dropdown-trigger div[role='button']", cfg.category)

    _select_dropdown_by_testid(page, "#enablement-state-select ytcp-dropdown-trigger div[role='button']", cfg.comments_state)
    _select_dropdown_by_testid(page, "#moderation-type-select ytcp-dropdown-trigger div[role='button']", cfg.comment_moderation)
    _select_dropdown_by_testid(page, "#allowed-commenter-mode-select ytcp-dropdown-trigger div[role='button']", cfg.allowed_commenters)
    _select_dropdown_by_testid(page, ".comment-sort-options ytcp-dropdown-trigger div[role='button']", cfg.comment_sort)
    _set_checkbox(dialog, "ytcp-form-checkbox.allow-ratings #checkbox", cfg.show_likes)


def _parse_schedule_date_parts(date_str: str) -> Optional[tuple[int, int, int]]:
    """Parse common date formats into (year, month, day) for locale-aware Intl formatting."""
    raw = (date_str or "").strip()
    for fmt in ("%Y-%m-%d", "%b %d, %Y", "%d %b %Y", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            dt = datetime.strptime(raw, fmt)
            return dt.year, dt.month, dt.day
        except ValueError:
            continue
    return None


def _parse_schedule_time_parts(time_str: str) -> Optional[tuple[int, int]]:
    """Parse 24h ('15:30') or 12h ('3:30 PM') time string into (hour_24, minute)."""
    raw = (time_str or "").strip()
    for fmt in ("%H:%M", "%H:%M:%S", "%I:%M %p", "%I:%M%p"):
        try:
            dt = datetime.strptime(raw.upper(), fmt)
            return dt.hour, dt.minute
        except ValueError:
            continue
    return None


def _configure_visibility(page: Page, dialog: Locator, cfg: UploadConfig) -> None:
    """Select Private / Unlisted / Public or Schedule with date, time, and timezone."""
    mode = cfg.visibility.upper()
    if mode in ("PRIVATE", "UNLISTED", "PUBLIC"):
        _click_radio(dialog, f'tp-yt-paper-radio-button[name="{mode}"]')
        return

    if mode != "SCHEDULE":
        raise ValueError(f"Unsupported visibility mode: {cfg.visibility}")

    # Expand Schedule section (modern YouTube Studio uses #second-container-expand-button;
    # older/variant UIs may expose #schedule-radio-button without name="SCHEDULE")
    scheduler = dialog.locator("ytcp-visibility-scheduler, ytcp-datetime-picker").first
    if not (scheduler.count() > 0 and scheduler.is_visible()):
        expand_btn = dialog.locator("#second-container-expand-button").first
        sched_radio = dialog.locator("tp-yt-paper-radio-button#schedule-radio-button").first
        second_container = dialog.locator("#second-container").first
        if expand_btn.count() > 0 and expand_btn.is_visible():
            expand_btn.scroll_into_view_if_needed()
            expand_btn.click()
        elif sched_radio.count() > 0 and sched_radio.is_visible():
            sched_radio.scroll_into_view_if_needed()
            if sched_radio.get_attribute("aria-checked") != "true":
                sched_radio.click()
        elif second_container.count() > 0 and second_container.is_visible():
            second_container.scroll_into_view_if_needed()
            second_container.click()
        else:
            raise RuntimeError("Không tìm thấy nút mở mục Lên lịch (Schedule) trên YouTube Studio.")

    dt_picker = dialog.locator("ytcp-datetime-picker").first
    dt_picker.wait_for(state="visible", timeout=10000)

    if cfg.schedule_date:
        date_trigger = dt_picker.locator("#datepicker-trigger ytcp-dropdown-trigger div[role='button'], #datepicker-trigger").first
        date_trigger.scroll_into_view_if_needed()
        date_trigger.click()

        date_input = page.locator("ytcp-date-picker tp-yt-paper-input#textbox input").last
        date_input.wait_for(state="visible", timeout=5000)

        date_value = cfg.schedule_date
        parts = _parse_schedule_date_parts(cfg.schedule_date)
        if parts is not None:
            y, m, d = parts
            localized = page.evaluate(
                """([yr, mo, dy]) => {
                    const lang = document.documentElement.lang || navigator.language || 'en';
                    return new Intl.DateTimeFormat(lang, {
                        month: 'short',
                        day: 'numeric',
                        year: 'numeric',
                    }).format(new Date(yr, mo - 1, dy));
                }""",
                [y, m, d],
            )
            if localized:
                date_value = str(localized).strip()

        date_input.click()
        date_input.press("ControlOrMeta+a")
        date_input.fill(date_value)
        date_input.press("Enter")
        page.wait_for_timeout(400)

    if cfg.schedule_time:
        time_input = dt_picker.locator("#time-of-day-container tp-yt-paper-input#textbox input, #time-of-day-container input").first
        time_input.wait_for(state="visible", timeout=5000)
        current_time_val = (time_input.input_value() or "").strip()

        time_value = cfg.schedule_time
        t_parts = _parse_schedule_time_parts(cfg.schedule_time)
        if t_parts is not None:
            hr, mn = t_parts
            if re.search(r"[AP]M", current_time_val, re.IGNORECASE):
                suffix = "PM" if hr >= 12 else "AM"
                hr12 = hr % 12 or 12
                time_value = f"{hr12}:{mn:02d} {suffix}"
            else:
                time_value = f"{hr:02d}:{mn:02d}"

        time_input.click()
        time_input.press("ControlOrMeta+a")
        time_input.fill(time_value)
        time_input.press("Enter")
        page.wait_for_timeout(400)
        # Blur input safely so dropdown closes and value commits
        time_input.evaluate("el => el.blur()")
        page.wait_for_timeout(200)

    if cfg.schedule_timezone:
        tz_btn = dialog.locator("ytcp-visibility-scheduler #timezone-select-button button, #timezone-select-button button").first
        if tz_btn.count() > 0 and tz_btn.is_visible():
            tz_query = cfg.schedule_timezone.strip()
            # Normalize GMT+0700 -> also match GMT+07:00
            m_off = re.match(r"^(?:GMT|UTC)([+-])(\d{2}):?(\d{2})$", tz_query, re.IGNORECASE)
            tz_candidates = [tz_query]
            if m_off:
                sign, hh_off, mm_off = m_off.groups()
                tz_candidates = [
                    f"GMT{sign}{hh_off}:{mm_off}",
                    f"GMT{sign}{hh_off}{mm_off}",
                    f"UTC{sign}{hh_off}:{mm_off}",
                ]
            tz_btn.click()
            tz_dialog = page.locator("tp-yt-paper-dialog:visible").last
            tz_dialog.wait_for(state="visible", timeout=5000)
            tz_item = None
            if tz_query.isdigit():
                cand = tz_dialog.locator(f'tp-yt-paper-item[test-id="{tz_query}"]').first
                if cand.count() > 0:
                    tz_item = cand
            else:
                for needle in tz_candidates:
                    cand = tz_dialog.locator("tp-yt-paper-item", has_text=needle).first
                    if cand.count() > 0:
                        tz_item = cand
                        break
            if tz_item is not None:
                tz_item.scroll_into_view_if_needed()
                tz_item.click()
                page.wait_for_timeout(300)
            else:
                # Close timezone dialog safely without pressing Escape (which can close upload dialog)
                header = dialog.locator(".header").first
                if header.count() > 0 and header.is_visible():
                    header.click(position={"x": 24, "y": 16})
                page.wait_for_timeout(200)


def _dismiss_studio_modals(page: Page) -> None:
    """Dismiss first-time 'Welcome to YouTube Studio' or promo overlays before clicking Create."""
    for _ in range(3):
        btn = page.locator(
            "ytcp-warm-welcome-dialog #dismiss-button button, "
            "ytcp-warm-welcome-dialog ytcp-button button, "
            "tp-yt-paper-dialog:visible #dismiss-button button, "
            "tp-yt-paper-dialog:visible #close-button button"
        ).first
        if btn.count() > 0 and btn.is_visible():
            try:
                btn.click(timeout=3000)
                page.wait_for_timeout(300)
                continue
            except Exception:
                pass
        backdrop = page.locator("tp-yt-iron-overlay-backdrop.opened").first
        if backdrop.count() > 0 and backdrop.is_visible():
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)
        else:
            break


def _dismiss_secondary_feature_dialog(page: Page) -> str:
    """Detect and cancel any feature-eligibility / phone-verification upsell dialog (e.g. 'Unlock more on YouTube')."""
    try:
        msg = page.evaluate(
            """() => {
                const dialogs = Array.from(document.querySelectorAll(
                    'ytcp-upsell-dialog, ytcp-feature-eligibility-upsell-dialog, ' +
                    'ytcp-feature-eligibility-dialog, ytcp-confirmation-dialog, ' +
                    'tp-yt-paper-dialog, ytcp-dialog, dialog, [role="dialog"]'
                ));
                for (const dlg of dialogs) {
                    if (dlg.matches('ytcp-uploads-dialog')) continue;
                    if (dlg.querySelector('#title-textarea, ytcp-video-metadata-editor')) continue;
                    const style = window.getComputedStyle(dlg);
                    if (style.display === 'none' || style.visibility === 'hidden') continue;
                    const rect = dlg.getBoundingClientRect();
                    if (rect.width < 50 || rect.height < 50) continue;

                    const txt = (dlg.innerText || '').trim();
                    if (!txt) continue;
                    const isFeatureGate =
                        dlg.matches('ytcp-upsell-dialog, ytcp-feature-eligibility-upsell-dialog, ytcp-feature-eligibility-dialog') ||
                        /unlock more on youtube|verify your phone number|add custom thumbnails|phone|verify|eligible|gain access|intermediate|mở khóa thêm|sử dụng thêm tính năng|xác minh số điện thoại|hình thu nhỏ tùy chỉnh|xác minh|số điện thoại|đủ điều kiện/i.test(txt);
                    if (!isFeatureGate) continue;

                    const closeBtn = dlg.querySelector(
                        '#cancel-button button, ytcp-button#cancel-button button, ' +
                        '#secondary-action-button button, #close-button button, #dismiss-button button, ' +
                        'button[aria-label="Cancel"], button[aria-label="Hủy"], button[aria-label="Huỷ"], ' +
                        'button[aria-label="Close"], button[aria-label="Đóng"]'
                    );
                    if (closeBtn) {
                        closeBtn.click();
                        return txt.slice(0, 300);
                    }

                    const buttons = Array.from(dlg.querySelectorAll('button'));
                    for (const btn of buttons) {
                        const label = (btn.innerText || btn.textContent || '').trim();
                        if (!label || /verify|xác minh/i.test(label)) continue;
                        if (/^(cancel|hủy|huỷ|close|đóng|not now|để sau|got it|đã hiểu)$/i.test(label)) {
                            btn.click();
                            return txt.slice(0, 300);
                        }
                    }
                    return txt.slice(0, 300);
                }
                return '';
            }"""
        )
        return str(msg or "").strip()
    except Exception:
        return ""


def _upload_thumbnail(
    page: Page, dialog: Locator, thumbnail_path: Optional[str]
) -> tuple[Optional[bool], str, str]:
    """Click Thumbnail Button #1 ('Upload file'), handle phone-verify popup, and confirm draft persistence.

    Returns `(thumbnail_applied, warning_code, warning_note)`.
    """
    if not thumbnail_path:
        return None, "", ""

    resolved_thumb = str(Path(thumbnail_path).expanduser().resolve())
    thumb_editor = dialog.locator("ytcp-video-thumbnail-editor").first
    try:
        thumb_editor.wait_for(state="visible", timeout=8000)
        thumb_editor.scroll_into_view_if_needed()
    except Exception:
        return False, "yt_thumb_missing_editor", "Không tìm thấy khung gắn Thumbnail trên YouTube Studio."

    select_btn = thumb_editor.locator(
        "ytcp-thumbnail-uploader button#select-button, "
        "ytcp-thumbnail-editor button#select-button, "
        "ytcp-video-custom-still-editor button#select-button, "
        "button#select-button"
    ).first
    thumb_input = thumb_editor.locator("input#file-loader, input[type='file']").first

    for _ in range(12):  # wait up to 6s for Polymer <ps-dom-if> to mount button#select-button
        if (select_btn.count() > 0 and select_btn.is_visible()) or thumb_input.count() > 0:
            break
        page.wait_for_timeout(500)

    phone_verify_msg = "Video đã đăng nhưng chưa gắn được Thumbnail — cần xác minh SĐT trên YouTube Studio để mở khóa."

    if select_btn.count() > 0 and select_btn.is_visible():
        if select_btn.is_disabled() or select_btn.get_attribute("aria-disabled") == "true":
            return False, "yt_thumb_phone_verify", phone_verify_msg
        try:
            with page.expect_file_chooser(timeout=4000) as fc_info:
                select_btn.click()
            fc_info.value.set_files(resolved_thumb)
        except Exception:
            page.wait_for_timeout(600)
            gate_msg = _dismiss_secondary_feature_dialog(page)
            if not gate_msg:
                page.wait_for_timeout(500)
                gate_msg = _dismiss_secondary_feature_dialog(page)
            if gate_msg:
                page.wait_for_timeout(400)
                return False, "yt_thumb_phone_verify", phone_verify_msg
            if thumb_input.count() > 0 and not thumb_input.is_disabled():
                thumb_input.set_input_files(resolved_thumb)
            else:
                return False, "yt_thumb_phone_verify", phone_verify_msg
    else:
        if _dismiss_secondary_feature_dialog(page):
            page.wait_for_timeout(400)
            return False, "yt_thumb_phone_verify", phone_verify_msg
        if thumb_input.count() == 0 or thumb_input.is_disabled():
            return False, "yt_thumb_phone_verify", phone_verify_msg
        thumb_input.set_input_files(resolved_thumb)

    # Give Polymer 1s to start XHR thumbnail upload or open any asynchronous eligibility modal
    page.wait_for_timeout(1000)
    stable_ticks = 0

    for _ in range(50):  # wait up to 25s for server upload + draft save confirmation
        if _dismiss_secondary_feature_dialog(page):
            page.wait_for_timeout(400)
            return False, "yt_thumb_phone_verify", phone_verify_msg

        err_loc = thumb_editor.locator(".error-tip-container").first
        if err_loc.count() > 0 and err_loc.is_visible():
            err_txt = err_loc.inner_text().strip()
            if err_txt:
                return False, "yt_thumb_rejected", f"YouTube từ chối ảnh bìa: {err_txt}"

        state = thumb_editor.evaluate(
            r"""(ed) => {
                const up = ed.querySelector('ytcp-thumbnail-uploader');
                if (!up) return { found: false };
                const hasSelected = up.hasAttribute('selected');
                const isUploading = up.hasAttribute('uploading');
                const activeSpinner = Boolean(
                    up.querySelector('tp-yt-paper-spinner-lite[active], tp-yt-paper-spinner[active]')
                );
                const img = up.querySelector('img#img-with-fallback, img');
                const imgSrc = img ? (img.getAttribute('src') || img.src || '') : '';
                const imgOk = Boolean(img && imgSrc && img.complete && img.naturalWidth > 0);
                const dlg = ed.closest('ytcp-uploads-dialog');
                let isSavingDraft = false;
                if (dlg) {
                    const headerTxt = (dlg.querySelector('.header, #header, ytcp-uploads-dialog-header') || {}).innerText || '';
                    isSavingDraft = /saving\.\.\.|đang lưu\.\.\./i.test(headerTxt);
                }
                return { found: true, hasSelected, isUploading, activeSpinner, imgOk, isSavingDraft };
            }"""
        )
        if (
            state.get("found")
            and state.get("hasSelected")
            and not state.get("isUploading")
            and not state.get("activeSpinner")
            and state.get("imgOk")
            and not state.get("isSavingDraft")
        ):
            stable_ticks += 1
            if stable_ticks >= 3:
                return True, "", ""
        else:
            stable_ticks = 0

        page.wait_for_timeout(500)

    return False, "yt_thumb_timeout", "Video đã đăng nhưng quá thời gian chờ YouTube lưu ảnh bìa."


_CREATE_BTN_SELECTOR = (
    'button[aria-label="Create"], button[aria-label="Tạo"], '
    "ytcp-button#create-icon button, #create-icon button"
)


def _goto_with_retry(page: Page, url: str, timeout: int = 45000) -> None:
    """Navigate with 1 automatic retry for transient network resets during account switches."""
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=timeout)
    except Exception as exc:
        err_msg = str(exc)
        if any(k in err_msg for k in ("NS_ERROR_NET_RESET", "ERR_NETWORK_CHANGED", "ERR_CONNECTION_RESET")):
            page.wait_for_timeout(1500)
            page.goto(url, wait_until="domcontentloaded", timeout=timeout)
        else:
            raise


def _wait_studio_ready_or_detect_mismatch(page: Page, channel_id: str, timeout_ms: int = 20000) -> bool:
    """Wait for YouTube Studio's Create button or detect active Brand Account mismatch early.

    Returns True when Studio is ready on `channel_id`, or False when the current session is
    active on a different YouTube Brand Account (e.g. 'Oops, you don't have permission' /
    'Switch account' / redirected to another `UC...` channel).
    """
    elapsed = 0
    step = 500
    while elapsed < timeout_ms:
        cur_url = page.url or ""
        if "accounts.google.com/ServiceLogin" in cur_url or "accounts.google.com/v3/signin" in cur_url:
            raise RuntimeError("Phiên đăng nhập Google/YouTube đã hết hạn — vui lòng đăng nhập lại profile.")

        try:
            _dismiss_studio_modals(page)
        except Exception:
            pass

        create_btn = page.locator(_CREATE_BTN_SELECTOR).first
        if create_btn.count() > 0 and create_btn.is_visible():
            if channel_id:
                m = re.search(r"/channel/(UC[^/?#]+)", page.url or "")
                if m and m.group(1) != channel_id:
                    return False
            return True

        if elapsed >= 1500:
            try:
                is_mismatch = page.evaluate(
                    """() => {
                        if (location.pathname.includes('channel_switcher')) return true;
                        if (document.querySelector(
                            'ytcp-permission-error, ytcp-error-page, #switch-account-button, ' +
                            'a[href*="channel_switcher"], ytcp-channel-creation-dialog'
                        )) {
                            return true;
                        }
                        const txt = (document.body ? document.body.innerText : '').toLowerCase();
                        if (!txt) return false;
                        return (
                            txt.includes("don't have permission") ||
                            txt.includes("do not have permission") ||
                            txt.includes("không có quyền") ||
                            (txt.includes("switch account") && (txt.includes("oops") || txt.includes("studio"))) ||
                            (txt.includes("chuyển đổi tài khoản") && (txt.includes("rất tiếc") || txt.includes("studio")))
                        );
                    }"""
                )
                if is_mismatch:
                    return False
            except Exception:
                pass

        page.wait_for_timeout(step)
        elapsed += step

    return False


def _open_youtube_switch_account_menu(page: Page) -> Locator:
    """Open YouTube home, click top-right avatar, and open the Switch account submenu."""
    _goto_with_retry(page, "https://www.youtube.com/")
    avatar_btn = page.locator("button#avatar-btn").first
    sign_in_btn = page.locator('a[href*="accounts.google.com/ServiceLogin"]').first

    elapsed = 0
    while elapsed < 20000:
        if avatar_btn.count() > 0 and avatar_btn.is_visible():
            break
        if elapsed >= 2500 and sign_in_btn.count() > 0 and sign_in_btn.is_visible():
            raise RuntimeError("Phiên đăng nhập Google/YouTube đã hết hạn — vui lòng đăng nhập lại profile.")
        page.wait_for_timeout(500)
        elapsed += 500
    else:
        avatar_btn.wait_for(state="visible", timeout=5000)

    avatar_btn.click()

    menu = page.locator("ytd-multi-page-menu-renderer").first
    menu.wait_for(state="visible", timeout=10000)

    switch_item = menu.locator(
        "yt-multi-page-menu-section-renderer:nth-of-type(1) ytd-compact-link-renderer[has-secondary]"
    ).first
    switch_item.wait_for(state="visible", timeout=10000)
    switch_item.click()

    items = page.locator("ytd-account-item-renderer")
    items.first.wait_for(state="visible", timeout=15000)
    page.wait_for_timeout(500)
    return items


def _match_account_item_index(items: Locator, cfg: UploadConfig) -> Optional[int]:
    """Find the 0-based index of the target Brand Account in `ytd-account-item-renderer`."""
    total = items.count()
    if total == 0:
        return None

    target_id = (cfg.channel_id or "").strip()
    target_handle = (cfg.channel_handle or "").strip().lstrip("@").lower()
    target_name = (cfg.channel_name or "").strip().lower()

    snapshots: list[dict[str, str]] = []
    for idx in range(total):
        item = items.nth(idx)
        try:
            info = item.evaluate(
                """(el) => {
                    const titleEl = el.querySelector('#channel-title');
                    const title = titleEl ? (titleEl.textContent || '').trim() : '';
                    const text = (el.innerText || el.textContent || '').trim();
                    let dataJson = '';
                    try {
                        dataJson = JSON.stringify(el.data || el.__data || {});
                    } catch (_) {}
                    return { title, text, dataJson };
                }"""
            )
        except Exception:
            txt = ""
            try:
                txt = item.inner_text().strip()
            except Exception:
                pass
            info = {"title": "", "text": txt, "dataJson": ""}
        snapshots.append(info)

    if target_id:
        for idx, info in enumerate(snapshots):
            if target_id in (info.get("dataJson") or "") or target_id in (info.get("text") or ""):
                return idx

    if target_handle:
        for idx, info in enumerate(snapshots):
            lines = [ln.strip().lstrip("@").lower() for ln in (info.get("text") or "").splitlines() if ln.strip()]
            if target_handle in lines:
                return idx
            data_lower = (info.get("dataJson") or "").lower()
            if f'"@{target_handle}"' in data_lower or f'"/{target_handle}"' in data_lower:
                return idx

    if target_name:
        for idx, info in enumerate(snapshots):
            title_lower = (info.get("title") or "").strip().lower()
            if title_lower and title_lower == target_name:
                return idx
            lines = [ln.strip().lower() for ln in (info.get("text") or "").splitlines() if ln.strip()]
            if lines and lines[0] == target_name:
                return idx

    return None


def _wait_account_switch_complete(page: Page, timeout_ms: int = 25000) -> None:
    """Wait until YouTube finishes `/signin?action_handle_signin=true` redirect and settles on home."""
    try:
        page.locator("ytd-account-item-renderer").first.wait_for(state="hidden", timeout=10000)
    except Exception:
        pass

    page.wait_for_timeout(1200)
    elapsed = 1200
    step = 400
    while elapsed < timeout_ms:
        cur_url = (page.url or "").lower()
        in_flight = (
            "/signin" in cur_url
            or "accounts.google.com" in cur_url
            or "channel_switcher" in cur_url
        )
        if not in_flight and "youtube.com" in cur_url:
            try:
                avatar_btn = page.locator("button#avatar-btn").first
                menu_open = page.locator("ytd-multi-page-menu-renderer").first
                if (
                    avatar_btn.count() > 0
                    and avatar_btn.is_visible()
                    and not (menu_open.count() > 0 and menu_open.is_visible())
                ):
                    page.wait_for_timeout(500)
                    return
            except Exception:
                pass
        page.wait_for_timeout(step)
        elapsed += step


def _switch_youtube_channel(page: Page, cfg: UploadConfig) -> bool:
    """Switch the browser's active YouTube Brand Account to `cfg` and open its Studio page."""
    items = _open_youtube_switch_account_menu(page)
    total = items.count()
    if total == 0:
        return False

    def _activate_and_verify(idx: int) -> bool:
        item = page.locator("ytd-account-item-renderer").nth(idx)
        is_selected = False
        try:
            sel_icon = item.locator("yt-icon#selected").first
            is_selected = sel_icon.count() > 0 and sel_icon.is_visible()
        except Exception:
            pass

        opt = item.locator('tp-yt-paper-icon-item[role="option"]').first
        if opt.count() > 0:
            opt.click()
        else:
            item.click()

        if not is_selected:
            _wait_account_switch_complete(page, timeout_ms=25000)
        else:
            page.wait_for_timeout(800)

        _goto_with_retry(page, f"https://studio.youtube.com/channel/{cfg.channel_id}")
        return _wait_studio_ready_or_detect_mismatch(page, cfg.channel_id, timeout_ms=25000)

    matched_idx = _match_account_item_index(items, cfg)
    if matched_idx is not None:
        return _activate_and_verify(matched_idx)

    # Fallback when only `channel_id` was provided (e.g. CLI) and `el.data` lacked `UC...`
    candidate_indices: list[int] = []
    for idx in range(total):
        try:
            sel_icon = items.nth(idx).locator("yt-icon#selected").first
            if sel_icon.count() > 0 and sel_icon.is_visible():
                continue
        except Exception:
            pass
        candidate_indices.append(idx)

    for attempt, idx in enumerate(candidate_indices):
        if attempt > 0:
            _open_youtube_switch_account_menu(page)
        if _activate_and_verify(idx):
            return True

    return False


def upload_youtube_video(page: Page, cfg: UploadConfig) -> UploadResult:
    """Execute the full YouTube Studio upload flow for a single video."""
    actor = HumanActor(page, persona=cfg.persona, enabled=cfg.enable_humanize)
    studio_url = f"https://studio.youtube.com/channel/{cfg.channel_id}"
    _goto_with_retry(page, studio_url)
    actor.idle_drift()

    if not _wait_studio_ready_or_detect_mismatch(page, cfg.channel_id, timeout_ms=20000):
        if not _switch_youtube_channel(page, cfg):
            target_label = cfg.channel_handle or cfg.channel_name or cfg.channel_id
            raise RuntimeError(
                f"Không thể chuyển sang kênh YouTube '{target_label}' ({cfg.channel_id}) trong profile hiện tại. "
                "Vui lòng kiểm tra lại phiên đăng nhập hoặc quét lại kênh."
            )

    if cfg.enable_warmup:
        actor.warmup("youtube")

    # 1. Open Upload dialog via Create -> Upload videos (language-independent)
    create_btn = page.locator(_CREATE_BTN_SELECTOR).first
    create_btn.wait_for(state="visible", timeout=15000)
    actor.think_pause(0.5, 1.2)
    _dismiss_studio_modals(page)
    upload_item = page.locator('tp-yt-paper-dialog:visible tp-yt-paper-item').first
    for _ in range(3):
        _dismiss_studio_modals(page)
        actor.click(create_btn)
        try:
            upload_item.wait_for(state="visible", timeout=3000)
            break
        except Exception:
            actor.think_pause(0.35, 0.75)
    upload_item.wait_for(state="visible", timeout=10000)
    actor.think_pause(0.2, 0.5)
    actor.click(upload_item)

    dialog = page.locator("ytcp-uploads-dialog").first
    dialog.locator("tp-yt-paper-dialog#dialog, .title-row, #select-files-button").first.wait_for(state="visible", timeout=30000)
    actor.think_pause(0.35, 0.85)

    # 2. Upload file
    resolved_video_path = Path(cfg.video_path).expanduser().resolve()
    file_input = dialog.locator('input[type="file"][name="Filedata"]').first
    file_input.set_input_files(str(resolved_video_path))

    # Wait for Details editor to load
    dialog.locator("#title-textarea #textbox").wait_for(state="visible", timeout=60000)

    # 3. Wait for link allocation OR fail-fast if daily upload limit / blocking error occurs
    video_link, original_filename = _wait_upload_initialized(page, dialog, resolved_video_path.name)
    actor.think_pause(0.4, 1.0)

    # 4. Basic details
    _fill_contenteditable(dialog, "#title-textarea #textbox", cfg.title, actor=actor)
    _check_upload_error(page, dialog)
    actor.think_pause(0.3, 0.8)
    _fill_contenteditable(dialog, "#description-textarea #textbox", cfg.description, actor=actor)

    thumb_applied, thumb_warn_code, thumb_note = _upload_thumbnail(page, dialog, cfg.thumbnail_path)

    _select_playlists(page, dialog, cfg.playlists)

    kids_name = "VIDEO_MADE_FOR_KIDS_MFK" if cfg.made_for_kids else "VIDEO_MADE_FOR_KIDS_NOT_MFK"
    _click_radio(dialog, f'ytkc-made-for-kids-select tp-yt-paper-radio-button[name="{kids_name}"]', actor=actor)

    if cfg.age_restricted is not None:
        actor.click(dialog.locator("ytcp-video-metadata-editor-basics button:has(#age-restriction-label)").first)
        age_name = "VIDEO_AGE_RESTRICTION_SELF" if cfg.age_restricted else "VIDEO_AGE_RESTRICTION_NONE"
        _click_radio(dialog, f'ytcp-age-restriction-select tp-yt-paper-radio-button[name="{age_name}"]', actor=actor)

    # 5. SHOW MORE
    _configure_advanced_section(page, dialog, cfg)

    # 6. Step through wizard until Visibility step is visible (handles 2/3/4-step wizards)
    next_btn = dialog.locator("#next-button button").first
    priv_radio = dialog.locator('tp-yt-paper-radio-button#private-radio-button[name="PRIVATE"], tp-yt-paper-radio-button[name="PRIVATE"]').first
    for _ in range(8):
        _check_upload_error(page, dialog)
        if priv_radio.count() > 0 and priv_radio.is_visible():
            break
        if next_btn.count() > 0 and next_btn.is_visible():
            actor.think_pause(0.3, 0.8)
            actor.click(next_btn)
        actor.think_pause(0.4, 0.85)
    _check_upload_error(page, dialog)
    priv_radio.wait_for(state="visible", timeout=20000)

    # Re-read video link once on Visibility step (usually generated by now)
    if not video_link:
        video_link, _ = _read_video_info(page, dialog, original_filename)

    # 7. Visibility / Schedule & Save
    _configure_visibility(page, dialog, cfg)
    if not cfg.dry_run:
        if thumb_applied:
            # Ensure thumbnail is still marked [selected] (in case SD frame extraction stole selection) and draft save finished
            try:
                reselected = dialog.evaluate(
                    """(dlg) => {
                        const up = dlg.querySelector('ytcp-video-thumbnail-editor ytcp-thumbnail-uploader');
                        if (!up) return false;
                        if (!up.hasAttribute('selected')) {
                            const target = up.querySelector('#thumbnail-container, #container, img') || up;
                            target.click();
                            return true;
                        }
                        return false;
                    }"""
                )
                if reselected:
                    page.wait_for_timeout(1200)
            except Exception:
                pass
            for _ in range(16):
                still_busy = dialog.evaluate(
                    r"""(dlg) => {
                        if (dlg.querySelector('ytcp-thumbnail-uploader[uploading]')) return true;
                        const hdr = (dlg.querySelector('.header, #header, ytcp-uploads-dialog-header') || {}).innerText || '';
                        return /saving\.\.\.|đang lưu\.\.\./i.test(hdr);
                    }"""
                )
                if not still_busy:
                    break
                page.wait_for_timeout(500)
        done_btn = dialog.locator("#done-button button").first
        for _ in range(180):
            if done_btn.get_attribute("aria-disabled") != "true" and not done_btn.is_disabled():
                break
            page.wait_for_timeout(1000)
        actor.review_before_submit()
        actor.click(done_btn)
        if cfg.enable_warmup:
            actor.cooldown("youtube")

        # Wait for either the upload dialog to close OR a post-publish share/processing popup to appear, then close it
        dlg_inner = dialog.locator("tp-yt-paper-dialog#dialog").first
        close_btn = page.locator(
            "ytcp-video-share-dialog #close-button button, "
            "ytcp-uploads-still-processing-dialog #close-button button, "
            "ytcp-uploads-still-processing-dialog ytcp-button button"
        ).first
        for _ in range(120):
            if not video_link:
                video_link, _ = _read_video_info(page, dialog, original_filename)
            if close_btn.count() > 0 and close_btn.is_visible():
                close_btn.click()
                break
            if dlg_inner.count() == 0 or not dlg_inner.is_visible():
                break
            page.wait_for_timeout(500)
        else:
            raise TimeoutError("Timed out waiting for YouTube upload confirmation or dialog close.")

    return UploadResult(
        video_link=video_link,
        original_filename=original_filename,
        visibility=cfg.visibility.upper(),
        thumbnail_applied=thumb_applied,
        thumbnail_note=thumb_note,
        thumbnail_warning_code=thumb_warn_code,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload a video to YouTube Studio.")
    parser.add_argument("--config", required=True, help="Path to JSON UploadConfig file.")
    parser.add_argument("--user-data-dir", default="./chrome_profile", help="Playwright persistent profile directory.")
    parser.add_argument("--cdp-url", default=None, help="Optional Chrome DevTools CDP URL (e.g. http://localhost:9222).")
    parser.add_argument("--headless", action="store_true", help="Run browser in headless mode.")
    args = parser.parse_args()

    raw = json.loads(Path(args.config).read_text(encoding="utf-8"))
    cfg = UploadConfig(**raw)

    with sync_playwright() as p:
        if args.cdp_url:
            browser = p.chromium.connect_over_cdp(args.cdp_url, no_defaults=True)
            context = browser.contexts[0]
            page = context.new_page()
            result = upload_youtube_video(page, cfg)
        else:
            context = p.chromium.launch_persistent_context(
                user_data_dir=args.user_data_dir,
                headless=args.headless,
                channel="chrome",
            )
            page = context.pages[0] if context.pages else context.new_page()
            result = upload_youtube_video(page, cfg)
            context.close()

    print(json.dumps(asdict(result), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
