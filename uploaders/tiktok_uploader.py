"""TikTok Studio Automated Video Uploader (Playwright, hỗ trợ đa ngôn ngữ VI/EN).

================================================================================
1. MÔ TẢ TỔNG QUAN
================================================================================
Script tự động hóa quy trình đăng video lên TikTok Studio Web
(https://www.tiktok.com/tiktokstudio/upload?from=webapp&tab=video) bằng Playwright.
Sử dụng các selector không phụ thuộc ngôn ngữ (`data-e2e`, `data-value`, `name`,
`role`) và tích hợp cơ chế tự động xử lý modal/tooltip phát sinh để tránh kẹt flow.

================================================================================
2. TÍNH NĂNG & CÁC THAM SỐ HỖ TRỢ (`TikTokUploadConfig`)
================================================================================
- Khởi tạo & Xử lý hộp thoại tự động:
  + `video_path` (str, bắt buộc): Đường dẫn tới file video cần đăng.
  + `discard_existing_draft` (bool, mặc định True): Bỏ bản nháp cũ nếu có banner draft.
  + `turn_on_auto_content_check` (bool, mặc định True): Chấp nhận modal bật kiểm tra tự động.
- Thông tin bài đăng (trừ Edit, Sounds, Text):
  + `description` (str | None): Caption / mô tả + #hashtag (nhập vào Draft.js editor).
  + `cover_path` (str | None): Đường dẫn ảnh bìa (upload qua modal Edit cover).
  + `location` (str | None): Địa điểm (tìm kiếm và chọn gợi ý đầu tiên).
- Lịch đăng & Quyền xem:
  + `schedule` (bool, mặc định False): True để chọn đăng hẹn giờ, False để đăng ngay.
  + `schedule_date` (str | None): Ngày hẹn giờ định dạng "YYYY-MM-DD" (vd: "2026-11-20").
  + `schedule_time` (str | None): Giờ hẹn giờ 24h "HH:MM" (làm tròn bước 5 phút, vd: "15:30").
  + `visibility` (str, mặc định "ONLY_YOU"):
    "EVERYONE" / "PUBLIC" ("0") | "FRIENDS" ("2") | "ONLY_YOU" / "PRIVATE" ("1").
- Cấu hình nâng cao (Show more & Checks):
  + `high_quality_upload` (bool | None): Bật tải lên chất lượng cao (tự bỏ qua nếu bị khóa).
  + `allow_comment` (bool | None): Cho phép bình luận.
  + `allow_reuse` (bool | None): Cho phép dùng lại nội dung (Duet / Stitch).
  + `disclose_content` (bool | None): Công bố nội dung thương mại.
  + `disclose_your_brand`, `disclose_branded_content` (bool | None): Tùy chọn con khi bật disclose.
  + `ai_generated` (bool | None): Gắn nhãn nội dung do AI tạo (tự xác nhận modal "Turn on").
  + `audience_control` (bool | None): Giới hạn đối tượng người xem (tự xác nhận modal "OK").
  + `music_copyright_check` (bool | None): Bật kiểm tra bản quyền nhạc.
  + `content_check_lite` (bool | None): Bật kiểm tra nội dung nhanh.
- An toàn khi thử nghiệm:
  + `dry_run` (bool, mặc định False): True để điền toàn bộ form nhưng không bấm Post.
- Kết quả trả về (`TikTokUploadResult`): `status`, `visibility`, `scheduled`.

================================================================================
3. HƯỚNG DẪN SỬ DỤNG CHI TIẾT
================================================================================
Cách 1 — Chạy qua CLI với profile Chrome riêng (lần đầu đăng nhập TikTok thủ công):
  python3 uploaders/tiktok_uploader.py \\
    --config uploaders/example_tiktok_config.json \\
    --user-data-dir ./chrome_profile

Cách 2 — Kết nối vào Chrome đang mở sẵn qua CDP (--remote-debugging-port=9222):
  python3 uploaders/tiktok_uploader.py \\
    --config uploaders/example_tiktok_config.json \\
    --cdp-url http://localhost:9222

Cách 3 — Import trực tiếp trong Python:
  from uploaders.tiktok_uploader import TikTokUploadConfig, upload_tiktok_video
  # Gọi upload_tiktok_video(page, TikTokUploadConfig(...)) với Playwright `page`.

================================================================================
4. LƯU Ý VẬN HÀNH
================================================================================
- Script tự động đóng các tooltip hướng dẫn (`.react-joyride__tooltip` -> "Got it")
  và các modal xác nhận (`TUXModal`, `Dialog__content`) khi bật AI/Audience/Schedule/Post.
- TikTok Studio Web dùng múi giờ trình duyệt và chỉ hỗ trợ chọn giờ theo bước 5 phút.
- Nếu công tắc High-quality upload bị TikTok khóa (`disabled`), script sẽ tự bỏ qua an toàn.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from playwright.sync_api import Locator, Page, sync_playwright

try:
    from uploaders.human_actor import HumanActor
except ImportError:
    from human_actor import HumanActor

TIKTOK_UPLOAD_URL = "https://www.tiktok.com/tiktokstudio/upload?from=webapp&tab=video"

VISIBILITY_MAP = {
    "EVERYONE": "0",
    "PUBLIC": "0",
    "0": "0",
    "FRIENDS": "2",
    "2": "2",
    "ONLY_YOU": "1",
    "PRIVATE": "1",
    "1": "1",
}


@dataclass
class TikTokUploadConfig:
    """All configurable parameters for uploading a video to TikTok Studio."""

    video_path: str

    # Initial overlays & draft handling
    discard_existing_draft: bool = True
    turn_on_auto_content_check: bool = True

    # Basic post details
    description: Optional[str] = None
    cover_path: Optional[str] = None
    location: Optional[str] = None

    # Schedule: if schedule_date or schedule_time is set (or schedule=True), switches to Schedule
    schedule: bool = False
    schedule_date: Optional[str] = None          # "YYYY-MM-DD", e.g. "2026-11-20"
    schedule_time: Optional[str] = None          # "HH:MM" (24h, 5-min steps), e.g. "15:30"

    # Visibility: "EVERYONE" ("0") | "FRIENDS" ("2") | "ONLY_YOU" ("1")
    visibility: str = "ONLY_YOU"

    # High quality upload (note: often disabled/locked on Web Studio)
    high_quality_upload: Optional[bool] = None

    # Show more -> Permissions & Disclosures
    allow_comment: Optional[bool] = None
    allow_reuse: Optional[bool] = None            # Reuse of content (Duet/Stitch)
    disclose_content: Optional[bool] = None
    disclose_your_brand: Optional[bool] = None
    disclose_branded_content: Optional[bool] = None
    ai_generated: Optional[bool] = None
    audience_control: Optional[bool] = None

    # Checks
    music_copyright_check: Optional[bool] = None
    content_check_lite: Optional[bool] = None

    # Safety flag: set True to fill everything without clicking final Post
    dry_run: bool = False

    # Human-like behavior controls
    persona: Optional[dict[str, Any]] = None
    enable_humanize: bool = True
    enable_warmup: bool = True


@dataclass
class TikTokUploadResult:
    """Result summary returned after upload/post."""

    status: str
    visibility: str
    scheduled: bool


def _dismiss_tutorials(page: Page) -> None:
    """Dismiss any React Joyride tutorial tooltips if present."""
    for _ in range(5):
        tooltip_btn = page.locator(
            ".react-joyride__tooltip .tutorial-tooltip__footer button.Button__root--type-primary"
        ).first
        if tooltip_btn.count() > 0 and tooltip_btn.is_visible():
            tooltip_btn.click()
            page.wait_for_timeout(300)
        else:
            break


def _handle_modal(page: Page, accept: bool = True, timeout_ms: int = 1500) -> bool:
    """Accept or cancel an active TUXModal or Dialog__content modal if one appears."""
    tux_modal = page.locator('div.TUXModal.common-modal[role="dialog"], div.TUXModal-overlay ~ div[role="dialog"], div[data-floating-ui-portal] div[role="dialog"]').last
    try:
        tux_modal.wait_for(state="visible", timeout=timeout_ms)
        btn_sel = (
            "button.Button__root--type-primary, button.TUXButton--primary"
            if accept
            else "button.Button__root--type-neutral, button.TUXButton--secondary"
        )
        btn = tux_modal.locator(btn_sel).first
        if btn.count() > 0 and btn.is_visible():
            btn.click()
            tux_modal.wait_for(state="hidden", timeout=5000)
            return True
    except Exception:
        pass

    std_dialog = page.locator('div.Dialog__content[role="dialog"]').last
    try:
        std_dialog.wait_for(state="visible", timeout=500)
        btn_cls = "Button__root--type-primary" if accept else "Button__root--type-neutral"
        btn = std_dialog.locator(f"button.{btn_cls}").first
        if btn.count() > 0 and btn.is_visible():
            btn.click()
            std_dialog.wait_for(state="hidden", timeout=5000)
            return True
    except Exception:
        pass

    return False


def _set_checkbox(checkbox_root: Locator, checked: Optional[bool]) -> None:
    """Toggle a TikTok `label.Checkbox__root` element to the desired state."""
    if checked is None:
        return
    checkbox_root.scroll_into_view_if_needed()
    inp = checkbox_root.locator("input.Checkbox__input[type='checkbox']").first
    is_checked = (
        inp.get_attribute("aria-checked") == "true"
        or inp.is_checked()
        or checkbox_root.get_attribute("data-checked") == "true"
    )
    if is_checked != checked:
        wrapper = checkbox_root.locator(".Checkbox__inputWrapper").first
        wrapper.click(force=True)


def _set_switch(page: Page, switch_root: Locator, enabled: Optional[bool]) -> bool:
    """Toggle a TikTok `.Switch__root` element and return whether it changed."""
    if enabled is None:
        return False
    switch_root.scroll_into_view_if_needed()
    if switch_root.get_attribute("data-disabled") == "true":
        return False
    inp = switch_root.locator("input[role='switch'].Switch__input").first
    if inp.is_disabled():
        return False
    is_on = (
        inp.get_attribute("aria-checked") == "true"
        or inp.is_checked()
        or switch_root.get_attribute("data-state") == "checked"
    )
    if is_on != enabled:
        switch_root.locator(".Switch__content").first.click(force=True)
        page.wait_for_timeout(300)
        return True
    return False


def _fill_description(page: Page, description: Optional[str], actor: Optional[HumanActor] = None) -> None:
    """Fill the Draft.js caption/description editor."""
    if description is None:
        return
    editor = page.locator('div.notranslate.public-DraftEditor-content[contenteditable="true"][role="combobox"]').first
    editor.scroll_into_view_if_needed()
    editor.wait_for(state="visible")
    if actor is not None:
        actor.type_text(editor, description, clear_first=True, is_contenteditable=True)
        actor.think_pause(0.25, 0.65)
    else:
        editor.click()
        editor.press("ControlOrMeta+a")
        editor.press("Backspace")
        page.keyboard.insert_text(description)
    editor.press("Escape")


def _set_cover(page: Page, cover_path: Optional[str], actor: Optional[HumanActor] = None) -> None:
    """Open Edit cover modal and upload a custom cover image."""
    if not cover_path:
        return
    trigger = page.locator('[data-e2e="cover_container"] .cover-container').first
    if actor is not None:
        actor.click(trigger)
    else:
        trigger.scroll_into_view_if_needed()
        trigger.click()

    dialog = page.locator('div.Dialog__content[role="dialog"]').last
    dialog.wait_for(state="visible")

    cover_input = dialog.locator('div.ImageUpload__uploadArea input[type="file"], input[type="file"]').first
    if cover_input.count() == 0:
        tabs = dialog.locator('[role="tab"], .Tabs__trigger')
        if tabs.count() >= 2:
            if actor is not None:
                actor.click(tabs.nth(1))
            else:
                tabs.nth(1).click()
            cover_input.wait_for(state="attached", timeout=5000)
    cover_input.set_input_files(str(Path(cover_path).expanduser().resolve()))
    if actor is not None:
        actor.think_pause(0.8, 1.5)
    else:
        page.wait_for_timeout(1000)

    save_btn = dialog.locator("button.header-button.Button__root--type-primary").first
    if actor is not None:
        actor.click(save_btn)
    else:
        save_btn.click()
    dialog.wait_for(state="hidden", timeout=10000)


def _set_location(page: Page, location: Optional[str], actor: Optional[HumanActor] = None) -> None:
    """Search and select a location from the POI autocomplete dropdown."""
    if not location:
        return
    search_input = page.locator(".poi-search input.Select__searchInput[type='text']").first
    if search_input.count() == 0:
        trigger = page.locator('.poi-search button.Select__trigger[role="combobox"]').first
        if actor is not None:
            actor.click(trigger)
        else:
            trigger.scroll_into_view_if_needed()
            trigger.click()
        search_input = page.locator(".poi-search input.Select__searchInput[type='text']").first

    if actor is not None:
        actor.type_text(search_input, location, clear_first=True, allow_typos=False)
    else:
        search_input.scroll_into_view_if_needed()
        search_input.fill(location)

    first_option = page.locator('div.Select__content div.Select__item[role="option"]').first
    first_option.wait_for(state="visible", timeout=5000)
    if actor is not None:
        actor.click(first_option)
    else:
        first_option.click()


def _set_schedule(page: Page, cfg: TikTokUploadConfig) -> None:
    """Select Now or Schedule, handle any confirmation modal, and pick date/time."""
    radios = page.locator('[data-e2e="schedule_container"] input.Radio__input[type="radio"][name="postSchedule"]')
    if not (cfg.schedule or cfg.schedule_date or cfg.schedule_time):
        radios.nth(0).locator("..").click(force=True)
        return

    radios.nth(1).locator("..").scroll_into_view_if_needed()
    radios.nth(1).locator("..").click(force=True)
    # Handle first-time Schedule confirmation modal if it appears
    _handle_modal(page, accept=True, timeout_ms=1500)

    picker = page.locator(".scheduled-picker").first
    picker.wait_for(state="visible", timeout=10000)

    inputs = picker.locator(".TUXFormField.TUXTextInput input.TUXTextInputCore-input[readonly]")
    time_input = inputs.nth(0)
    date_input = inputs.nth(1)

    # 1. Pick DATE first so future-day time slots are unlocked in the timepicker
    if cfg.schedule_date:
        target = datetime.strptime(cfg.schedule_date, "%Y-%m-%d")
        current_str = (date_input.input_value() or "").strip() or datetime.now().strftime("%Y-%m-%d")
        try:
            current = datetime.strptime(current_str, "%Y-%m-%d")
        except ValueError:
            current = datetime.now()
        month_diff = (target.year - current.year) * 12 + (target.month - current.month)

        date_input.scroll_into_view_if_needed()
        date_input.click()
        cal = page.locator(".calendar-wrapper").first
        cal.wait_for(state="visible", timeout=5000)

        arrows = cal.locator(".month-header-wrapper span.arrow")
        if month_diff > 0:
            for _ in range(month_diff):
                arrows.nth(1).click()
                page.wait_for_timeout(200)
        elif month_diff < 0:
            for _ in range(-month_diff):
                arrows.nth(0).click()
                page.wait_for_timeout(200)

        day_opt = cal.locator(f'.day-span-container span.day.valid:text-is("{target.day}")').first
        if day_opt.count() == 0:
            raise RuntimeError(
                f"Ngày hẹn giờ '{cfg.schedule_date}' không hợp lệ hoặc ngoài phạm vi cho phép của TikTok (tối đa 10 ngày)."
            )
        day_opt.click()
        cal.wait_for(state="hidden", timeout=5000)
        page.wait_for_timeout(200)

    # 2. Pick TIME second using the two separate scroll containers (nth(0)=hour, nth(1)=minute)
    if cfg.schedule_time:
        hh_raw, mm_raw = cfg.schedule_time.split(":")
        hh = f"{int(hh_raw):02d}"
        mm_rounded = f"{(int(mm_raw) // 5) * 5:02d}"
        expected_time = f"{hh}:{mm_rounded}"

        time_input.scroll_into_view_if_needed()
        time_input.click()

        scroll_containers = page.locator(".tiktok-timepicker-time-scroll-container")
        scroll_containers.nth(0).wait_for(state="visible", timeout=5000)
        scroll_containers.nth(1).wait_for(state="visible", timeout=5000)
        page.wait_for_timeout(200)

        for col_idx, val, label in ((0, hh, "giờ"), (1, mm_rounded, "phút")):
            col = scroll_containers.nth(col_idx)
            opt = col.locator(f'.tiktok-timepicker-option-text:text-is("{val}")').first
            if opt.count() == 0:
                raise RuntimeError(
                    f"Không tìm thấy mốc {label} '{val}' trong bộ chọn giờ TikTok (giờ hẹn phải cách hiện tại ít nhất 15 phút)."
                )
            is_disabled = opt.evaluate(
                """(el) => {
                    const item = el.closest('.tiktok-timepicker-option-item') || el.parentElement;
                    const col = el.closest('.tiktok-timepicker-time-scroll-container');
                    if (col) {
                        const targetTop = el.offsetTop - (col.clientHeight / 2) + (el.clientHeight / 2);
                        col.scrollTop = Math.max(0, targetTop);
                    }
                    const cls = (el.className || '') + ' ' + (item ? (item.className || '') : '');
                    return /disabled/i.test(cls) || el.getAttribute('aria-disabled') === 'true';
                }"""
            )
            if is_disabled:
                raise RuntimeError(
                    f"Mốc {label} '{val}' đang bị TikTok khóa (giờ hẹn đăng cần cách hiện tại ít nhất 15 phút)."
                )
            page.wait_for_timeout(150)
            opt.click()
            page.wait_for_timeout(250)

        # Close timepicker popup cleanly
        if scroll_containers.first.is_visible():
            time_input.click()
            page.wait_for_timeout(200)
        if scroll_containers.first.is_visible():
            caption = page.locator('[data-e2e="caption_container"]').first
            if caption.count() > 0 and caption.is_visible():
                caption.click(position={"x": 5, "y": 5})
            else:
                page.keyboard.press("Escape")
            page.wait_for_timeout(200)

        # Wait briefly for wheel animation debounce to settle on expected_time
        for _ in range(10):
            if (time_input.input_value() or "").strip() == expected_time:
                break
            page.wait_for_timeout(150)


def _set_visibility(page: Page, visibility: str, actor: Optional[HumanActor] = None) -> str:
    """Select Everyone / Friends / Only you using language-independent `data-value`."""
    code = VISIBILITY_MAP.get(visibility.upper())
    if code is None:
        raise ValueError(f"Unsupported TikTok visibility: {visibility}")

    container = page.locator('[data-e2e="video_visibility_container"]').first
    trigger = container.locator('button.Select__trigger[role="combobox"]').first
    if actor is not None:
        actor.click(trigger)
    else:
        trigger.scroll_into_view_if_needed()
        trigger.click()

    option = page.locator(f'div.Select__item[role="option"][data-value*="{code}"]').last
    option.wait_for(state="visible")
    if actor is not None:
        actor.think_pause(0.2, 0.55)
        actor.click(option)
    else:
        option.click()
    return code


def _configure_advanced_options(page: Page, cfg: TikTokUploadConfig) -> None:
    """Expand Show more and configure all advanced switches & checkboxes."""
    adv_btn = page.locator('[data-e2e="advanced_settings_container"]').first
    if adv_btn.count() > 0:
        adv_btn.scroll_into_view_if_needed()
        if "collapsed" in (adv_btn.get_attribute("class") or ""):
            adv_btn.click()
            page.locator(".options-form").first.wait_for(state="visible")

    perms = page.locator('[data-e2e="user_perm_container"] .checkbox-container label.Checkbox__root')
    if perms.count() >= 1:
        _set_checkbox(perms.nth(0), cfg.allow_comment)
    if perms.count() >= 2:
        _set_checkbox(perms.nth(1), cfg.allow_reuse)

    disclose_switch = page.locator('[data-e2e="disclose_content_container"] .Switch__root').first
    if disclose_switch.count() > 0:
        _set_switch(page, disclose_switch, cfg.disclose_content)
        if cfg.disclose_content:
            brand_boxes = page.locator(
                '[data-e2e="disclose_content_container"] ~ div.container .title-line label.Checkbox__root'
            )
            if brand_boxes.count() >= 1:
                _set_checkbox(brand_boxes.nth(0), cfg.disclose_your_brand)
            if brand_boxes.count() >= 2:
                _set_checkbox(brand_boxes.nth(1), cfg.disclose_branded_content)

    aigc_switch = page.locator('[data-e2e="aigc_container"] .Switch__root').first
    if aigc_switch.count() > 0 and _set_switch(page, aigc_switch, cfg.ai_generated):
        if cfg.ai_generated:
            _handle_modal(page, accept=True, timeout_ms=2000)

    aud_switch = page.locator(".formItem-odmAN0 .Switch__root").first
    if aud_switch.count() > 0 and _set_switch(page, aud_switch, cfg.audience_control):
        if cfg.audience_control:
            _handle_modal(page, accept=True, timeout_ms=2000)

    copyright_switch = page.locator('[data-e2e="copyright_container"] .Switch__root').first
    if copyright_switch.count() > 0:
        _set_switch(page, copyright_switch, cfg.music_copyright_check)

    lite_switch = page.locator("div.content-check__divider + div .headline-switch .Switch__root").first
    if lite_switch.count() > 0:
        _set_switch(page, lite_switch, cfg.content_check_lite)


def upload_tiktok_video(page: Page, cfg: TikTokUploadConfig) -> TikTokUploadResult:
    """Execute the full TikTok Studio upload flow."""
    actor = HumanActor(page, persona=cfg.persona, enabled=cfg.enable_humanize)
    page.goto(TIKTOK_UPLOAD_URL, wait_until="domcontentloaded")
    actor.idle_drift()
    if cfg.enable_warmup:
        actor.warmup("tiktok")
    else:
        actor.think_pause(0.4, 1.0)

    # 1. Handle existing local draft banner & any confirmation modal if present
    draft_banner = page.locator('[data-e2e="local_draft_container"]').first
    try:
        draft_banner.wait_for(state="visible", timeout=3000)
        btn_sel = ".Button__root--type-ghost" if cfg.discard_existing_draft else ".Button__root--type-stroke"
        actor.click(draft_banner.locator(btn_sel).first)
        _handle_modal(page, accept=True, timeout_ms=2000)
    except Exception:
        pass
    _handle_modal(page, accept=True, timeout_ms=1000)
    _dismiss_tutorials(page)

    # 2. Upload video file (prefer file_chooser via Select video button, fallback to input[type="file"])
    resolved_video = str(Path(cfg.video_path).expanduser().resolve())
    select_btn = page.locator('button[data-e2e="select_video_button"]').first
    select_btn.wait_for(state="visible", timeout=30000)
    actor.think_pause(0.3, 0.8)
    try:
        with page.expect_file_chooser(timeout=5000) as fc_info:
            actor.click(select_btn)
        fc_info.value.set_files(resolved_video)
    except Exception:
        file_input = page.locator('[data-e2e="select_video_container"] input[type="file"], input[type="file"]').first
        file_input.wait_for(state="attached", timeout=15000)
        file_input.set_input_files(resolved_video)

    # 3. Wait for editor & handle auto-popups / tutorials
    page.locator('button[data-e2e="post_video_button"]').first.wait_for(state="visible", timeout=60000)
    _handle_modal(page, accept=cfg.turn_on_auto_content_check, timeout_ms=3000)
    _dismiss_tutorials(page)
    actor.think_pause(0.5, 1.2)

    # 4. Fill form fields
    _fill_description(page, cfg.description, actor=actor)
    actor.think_pause(0.3, 0.8)
    _set_cover(page, cfg.cover_path, actor=actor)
    _set_location(page, cfg.location, actor=actor)
    _set_schedule(page, cfg)
    actor.think_pause(0.25, 0.7)
    vis_code = _set_visibility(page, cfg.visibility, actor=actor)

    hq_switch = page.locator(".headline-wrapper .headline-switch .Switch__root").first
    if hq_switch.count() > 0:
        _set_switch(page, hq_switch, cfg.high_quality_upload)

    _configure_advanced_options(page, cfg)
    _dismiss_tutorials(page)

    # 5. Post / Schedule
    if not cfg.dry_run:
        post_btn = page.locator('button[data-e2e="post_video_button"]').first
        actor.review_before_submit()
        actor.click(post_btn)
        # Handle any confirmation modal (e.g. "Continue to post?" while checks run)
        _handle_modal(page, accept=True, timeout_ms=3000)
        # Wait for redirect away from upload page, post button disappearing, or success modal
        for _ in range(120):
            if "/upload" not in page.url:
                break
            if post_btn.count() == 0 or not post_btn.is_visible():
                break
            if _handle_modal(page, accept=True, timeout_ms=300):
                break
            page.wait_for_timeout(500)
        if cfg.enable_warmup:
            actor.cooldown("tiktok")
        status = "POSTED"
    else:
        status = "DRY_RUN_READY"

    return TikTokUploadResult(
        status=status,
        visibility=vis_code,
        scheduled=bool(cfg.schedule or cfg.schedule_date or cfg.schedule_time),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload a video to TikTok Studio.")
    parser.add_argument("--config", required=True, help="Path to JSON TikTokUploadConfig file.")
    parser.add_argument("--user-data-dir", default="./chrome_profile", help="Playwright persistent profile directory.")
    parser.add_argument("--cdp-url", default=None, help="Optional Chrome DevTools CDP URL (e.g. http://localhost:9222).")
    parser.add_argument("--headless", action="store_true", help="Run browser in headless mode.")
    args = parser.parse_args()

    raw = json.loads(Path(args.config).read_text(encoding="utf-8"))
    cfg = TikTokUploadConfig(**raw)

    with sync_playwright() as p:
        if args.cdp_url:
            browser = p.chromium.connect_over_cdp(args.cdp_url, no_defaults=True)
            context = browser.contexts[0]
            page = context.new_page()
            result = upload_tiktok_video(page, cfg)
        else:
            context = p.chromium.launch_persistent_context(
                user_data_dir=args.user_data_dir,
                headless=args.headless,
                channel="chrome",
            )
            page = context.pages[0] if context.pages else context.new_page()
            result = upload_tiktok_video(page, cfg)
            context.close()

    print(json.dumps(asdict(result), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
