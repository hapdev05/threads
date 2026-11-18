"""Social Media Channel Scanner (YouTube & TikTok, hỗ trợ đa ngôn ngữ VI/EN).

================================================================================
1. MÔ TẢ TỔNG QUAN
================================================================================
Script tự động quét toàn bộ các kênh mạng xã hội đang đăng nhập trong một
Chrome profile (hỗ trợ nhiều kênh YouTube trên 1 profile và 1 kênh TikTok):
- YouTube: Mở `youtube.com` -> mở popup tài khoản -> quét danh sách kênh trong
  "Switch account" -> chuyển lần lượt từng kênh -> vào YouTube Studio ->
  Customization (`/editing/profile`) để trích xuất đầy đủ thông tin kênh.
- TikTok: Mở `tiktok.com` -> vào Profile ở sidebar trái -> mở modal
  "Edit profile" để trích xuất thông tin tài khoản và chỉ số trang cá nhân.

================================================================================
2. DỮ LIỆU TRÍCH XUẤT
================================================================================
- Mỗi kênh YouTube (`YouTubeChannelInfo`):
  + `channel_id`: Mã kênh `UC...` (trích từ URL Studio hoặc Channel URL).
  + `name`: Tên hiển thị của kênh.
  + `handle`: Tên người dùng `@handle`.
  + `description`: Mô tả kênh.
  + `channel_url`: Đường dẫn gốc của kênh (`https://www.youtube.com/channel/UC...`).
  + `avatar_url`: URL ảnh đại diện.
  + `banner_url`: URL / data URI ảnh bìa (cover) nếu kênh có cài đặt.
  + `contact_email`: Email liên hệ doanh nghiệp (nếu có).
  + `subscribers`: Số người đăng ký hiển thị trong bộ chuyển kênh.
- Kênh TikTok (`TikTokChannelInfo`):
  + `username`: Tên người dùng (`@username` không kèm `@`).
  + `name`: Tên hiển thị.
  + `bio`: Tiểu sử.
  + `profile_url`: Đường dẫn trang cá nhân (`https://www.tiktok.com/@...`).
  + `profile_link`: Link hiển thị trong modal Edit profile.
  + `avatar_url`: URL ảnh đại diện.
  + `following_count`, `followers_count`, `likes_count`: Chỉ số trên trang Profile.

================================================================================
3. HƯỚNG DẪN SỬ DỤNG CHI TIẾT
================================================================================
Cách 1 — Quét cả YouTube và TikTok bằng profile Chrome đã đăng nhập:
  python3 uploaders/channel_scanner.py \\
    --user-data-dir ./chrome_profile \\
    --output channels.json

Cách 2 — Kết nối vào Chrome đang mở sẵn qua CDP (--remote-debugging-port=9222):
  python3 uploaders/channel_scanner.py \\
    --cdp-url http://localhost:9222 \\
    --output channels.json

Cách 3 — Chỉ quét 1 nền tảng (youtube hoặc tiktok):
  python3 uploaders/channel_scanner.py \\
    --platforms youtube \\
    --cdp-url http://localhost:9222

Cách 4 — Import trực tiếp trong Python (CLI hoặc BrowserContext từ Camoufox/Donut):
  from uploaders.channel_scanner import scan_all_channels, scan_channels_in_context
  data = scan_channels_in_context(context, platforms=("youtube", "tiktok"))

================================================================================
4. XỬ LÝ CÁC TRẠNG THÁI BIÊN THỰC TẾ
================================================================================
- TikTok chưa đăng nhập: Phân biệt `<a data-e2e="nav-profile" href="/@">` (rỗng username)
  với `/@<username>` thật để thoát nhanh ~2.5s không bị treo timeout.
- YouTube kênh mới tạo / chưa tạo kênh: Tự đóng modal chào mừng Studio lần đầu
  (`ytcp-warm-welcome-dialog`), điều hướng thẳng qua `href` tới `/editing/profile`,
  và bỏ qua an toàn nếu tài khoản mở hộp thoại `ytcp-channel-creation-dialog`.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional

from playwright.sync_api import BrowserContext, Page, sync_playwright

VALID_PLATFORMS = ("youtube", "tiktok")


@dataclass
class YouTubeChannelInfo:
    """Metadata extracted for a single YouTube channel."""

    channel_id: str
    name: str
    handle: str
    description: str
    channel_url: str
    avatar_url: str
    banner_url: Optional[str]
    contact_email: str
    subscribers: str


@dataclass
class TikTokChannelInfo:
    """Metadata extracted for the logged-in TikTok profile."""

    username: str
    name: str
    bio: str
    profile_url: str
    profile_link: str
    avatar_url: str
    following_count: str
    followers_count: str
    likes_count: str


def _safe_text(page: Page, selector: str) -> str:
    """Return stripped inner_text of first matching element, or empty string."""
    loc = page.locator(selector).first
    if loc.count() == 0:
        return ""
    return loc.inner_text().strip()


def _safe_input_value(page: Page, selector: str) -> str:
    """Return input_value of first matching element, or empty string."""
    loc = page.locator(selector).first
    if loc.count() == 0:
        return ""
    return loc.input_value().strip()


def _safe_attr(page: Page, selector: str, attr: str) -> Optional[str]:
    """Return attribute value of first matching element, or None."""
    loc = page.locator(selector).first
    if loc.count() == 0:
        return None
    return loc.get_attribute(attr)


def _goto_with_retry(page: Page, url: str, attempts: int = 2) -> None:
    """Navigate to URL with a short retry for transient Firefox/Camoufox network resets."""
    last_exc: Optional[Exception] = None
    for idx in range(attempts):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            return
        except Exception as exc:
            last_exc = exc
            if idx + 1 < attempts:
                page.wait_for_timeout(1000)
    if last_exc:
        raise last_exc


def _wait_youtube_auth_state(page: Page, timeout_ms: int = 20000) -> bool:
    """Return True if logged-in `button#avatar-btn` appears, False if signed out."""
    avatar_btn = page.locator("button#avatar-btn").first
    sign_in_btn = page.locator('ytd-masthead a[href*="accounts.google.com/ServiceLogin"]').first
    elapsed = 0
    step = 400
    while elapsed < timeout_ms:
        if avatar_btn.count() > 0 and avatar_btn.is_visible():
            return True
        if elapsed >= 2000 and sign_in_btn.count() > 0 and sign_in_btn.is_visible():
            return False
        page.wait_for_timeout(step)
        elapsed += step
    return avatar_btn.count() > 0 and avatar_btn.is_visible()


def _open_youtube_switch_account(page: Page) -> None:
    """Open YouTube home, click top-right avatar, and open Switch account submenu."""
    _goto_with_retry(page, "https://www.youtube.com/")
    avatar_btn = page.locator("button#avatar-btn").first
    avatar_btn.wait_for(state="visible", timeout=20000)
    avatar_btn.click()

    menu = page.locator("ytd-multi-page-menu-renderer").first
    menu.wait_for(state="visible", timeout=10000)

    switch_item = menu.locator(
        "yt-multi-page-menu-section-renderer:nth-of-type(1) ytd-compact-link-renderer[has-secondary]"
    ).first
    switch_item.wait_for(state="visible", timeout=10000)
    switch_item.click()

    page.locator("ytd-account-item-renderer").first.wait_for(state="visible", timeout=15000)


def _dismiss_youtube_studio_modals(page: Page) -> None:
    """Dismiss first-time 'Welcome to YouTube Studio' or promo dialogs if present."""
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


def _extract_current_youtube_studio_channel(page: Page, subscribers: str) -> Optional[YouTubeChannelInfo]:
    """Open YouTube Studio -> Customization -> Profile and extract channel details.

    Returns None if this Google account has not created a YouTube channel yet.
    """
    studio_link = page.locator('ytd-multi-page-menu-renderer a[href*="studio.youtube.com"]').first
    try:
        studio_link.wait_for(state="visible", timeout=8000)
    except Exception:
        return None
    studio_link.click()

    custom_link = page.locator('ytcp-navigation-drawer a[href*="/editing"]').first
    create_channel_dlg = page.locator("ytcp-channel-creation-dialog, #create-channel-button").first
    for _ in range(60):
        if create_channel_dlg.count() > 0 and create_channel_dlg.is_visible():
            return None
        if custom_link.count() > 0:
            href = (custom_link.get_attribute("href") or "").strip()
            if href:
                break
        page.wait_for_timeout(500)
    else:
        return None

    _dismiss_youtube_studio_modals(page)
    editing_href = (custom_link.get_attribute("href") or "").strip()
    if editing_href.startswith("/"):
        _goto_with_retry(page, f"https://studio.youtube.com{editing_href}")
    elif editing_href.startswith("http"):
        _goto_with_retry(page, editing_href)
    else:
        custom_link.click()
    _dismiss_youtube_studio_modals(page)

    name_sel = "ytcp-channel-editing-channel-name input.ytcpChannelEditingChannelNameBrandNameInput"
    page.locator(name_sel).first.wait_for(state="visible", timeout=30000)
    page.wait_for_function(
        f"() => {{ const el = document.querySelector('{name_sel}'); return el && el.value.trim().length > 0; }}",
        timeout=20000,
    )

    channel_url = _safe_input_value(page, "ytcp-channel-url input.ytcpChannelUrlReadonlyInput")
    match = re.search(r"/channel/(UC[^/?#]+)", page.url) or re.search(r"/channel/(UC[^/?#]+)", channel_url)
    channel_id = match.group(1) if match else ""

    raw_handle = _safe_input_value(page, "ytcp-channel-editing-channel-handle input.YtcpChannelEditingChannelHandleHandleInput")
    handle = f"@{raw_handle}" if raw_handle and not raw_handle.startswith("@") else raw_handle

    return YouTubeChannelInfo(
        channel_id=channel_id,
        name=_safe_input_value(page, name_sel),
        handle=handle,
        description=_safe_text(
            page,
            'ytcp-channel-editing-profile-tab ytcp-social-suggestions-textbox #textbox[contenteditable="true"]',
        ),
        channel_url=channel_url,
        avatar_url=_safe_attr(page, "ytcp-profile-image-upload img.profile-preview", "src") or "",
        banner_url=_safe_attr(page, "ytcp-banner-upload ytcp-banner-preview image.ytcpBannerPreviewSvgImage", "href"),
        contact_email=_safe_input_value(page, "ytcp-form-input-container#business-email input"),
        subscribers=subscribers,
    )


def scan_youtube_channels(page: Page) -> list[YouTubeChannelInfo]:
    """Scan all YouTube channels accessible in the current browser session."""
    _goto_with_retry(page, "https://www.youtube.com/")
    if not _wait_youtube_auth_state(page, timeout_ms=20000):
        return []

    _open_youtube_switch_account(page)
    items = page.locator("ytd-account-item-renderer")
    total = items.count()
    channels: list[YouTubeChannelInfo] = []

    for idx in range(total):
        if idx > 0:
            _open_youtube_switch_account(page)
            items = page.locator("ytd-account-item-renderer")

        item = items.nth(idx)
        sec_texts = item.locator("yt-formatted-string[secondary]")
        subscribers = sec_texts.nth(1).inner_text().strip() if sec_texts.count() >= 2 else ""

        is_selected = item.locator("yt-icon#selected").is_visible()
        if is_selected:
            back_btn = page.locator("ytd-button-renderer#back-button button").first
            back_btn.click()
        else:
            item.locator('tp-yt-paper-icon-item[role="option"]').first.click()
            page.locator("button#avatar-btn").first.wait_for(state="visible", timeout=20000)
            page.locator("button#avatar-btn").first.click()
            page.locator("ytd-multi-page-menu-renderer").first.wait_for(state="visible", timeout=10000)

        ch_info = _extract_current_youtube_studio_channel(page, subscribers)
        if ch_info is not None:
            channels.append(ch_info)

    return channels


def scan_tiktok_channel(page: Page) -> Optional[TikTokChannelInfo]:
    """Scan the logged-in TikTok profile via left sidebar Profile -> Edit profile modal.

    Note: Unauthenticated TikTok pages still render `<a data-e2e="nav-profile" href="/@">`
    (empty username after `/@`) alongside `[data-e2e="top-login-button"]`. Only treat the
    session as logged in when `href` resolves to `/@<non-empty-username>`.
    """
    _goto_with_retry(page, "https://www.tiktok.com/foryou")
    nav_profile = page.locator('a[data-e2e="nav-profile"]').first
    login_btns = page.locator('[data-e2e="top-login-button"], button#header-login-button, [data-e2e="nav-login-button"]')

    username_slug: Optional[str] = None
    elapsed = 0
    step = 400
    while elapsed < 20000:
        if nav_profile.count() > 0:
            href = (nav_profile.get_attribute("href") or "").strip()
            m = re.search(r"/@([^/?#\s]+)", href)
            if m:
                username_slug = m.group(1)
                break
        if elapsed >= 2500 and login_btns.count() > 0 and login_btns.first.is_visible():
            return None
        page.wait_for_timeout(step)
        elapsed += step

    if not username_slug:
        return None

    _goto_with_retry(page, f"https://www.tiktok.com/@{username_slug}")

    edit_btn = page.locator('[data-e2e="edit-profile-entrance"]').first
    for _ in range(50):
        if edit_btn.count() > 0 and edit_btn.is_visible():
            break
        if login_btns.count() > 0 and login_btns.first.is_visible():
            return None
        page.wait_for_timeout(500)
    else:
        return None

    profile_url = page.url
    following_count = _safe_text(page, '[data-e2e="following-count"]')
    followers_count = _safe_text(page, '[data-e2e="followers-count"]')
    likes_count = _safe_text(page, '[data-e2e="likes-count"]')

    edit_btn.click()
    modal = page.locator('[role="dialog"][data-e2e="edit-profile-popup"]').first
    modal.wait_for(state="visible", timeout=10000)

    uname_sel = '[data-e2e="edit-profile-username-input"] input'
    for _ in range(20):
        if _safe_input_value(page, uname_sel):
            break
        page.wait_for_timeout(200)

    extracted_username = _safe_input_value(page, uname_sel) or username_slug
    extracted_avatar = (
        _safe_attr(page, '[data-e2e="edit-profile-avatar"] img', "src")
        or _safe_attr(page, '[data-e2e="user-avatar"] img', "src")
        or ""
    )

    info = TikTokChannelInfo(
        username=extracted_username,
        name=_safe_input_value(page, '[data-e2e="edit-profile-name-input"] input') or _safe_text(page, '[data-e2e="user-subtitle"]'),
        bio=_safe_input_value(page, 'textarea[data-e2e="edit-profile-bio-input"]') or _safe_text(page, '[data-e2e="user-bio"]'),
        profile_url=profile_url,
        profile_link=_safe_text(page, '[data-e2e="edit-profile-username-link"]'),
        avatar_url=extracted_avatar,
        following_count=following_count,
        followers_count=followers_count,
        likes_count=likes_count,
    )

    try:
        close_btn = modal.locator('[data-e2e="edit-profile-close"], [data-e2e="edit-profile-cancel"]').first
        if close_btn.count() > 0 and close_btn.is_visible():
            close_btn.click(force=True)
        else:
            page.keyboard.press("Escape")
    except Exception:
        pass

    return info


def scan_channels_in_context(
    context: BrowserContext,
    platforms: tuple[str, ...] = VALID_PLATFORMS,
) -> dict[str, Any]:
    """Scan all requested social media platforms inside an existing BrowserContext."""
    results: dict[str, Any] = {}
    for platform in platforms:
        page = context.new_page()
        try:
            if platform == "youtube":
                yt_channels = scan_youtube_channels(page)
                results["youtube"] = {
                    "ok": True,
                    "count": len(yt_channels),
                    "channels": [asdict(ch) for ch in yt_channels],
                }
                if not yt_channels:
                    results["youtube"]["hint"] = (
                        f"No logged-in YouTube avatar found at {page.url}. "
                        "Check --user-data-dir / --profile-directory or log in first."
                    )
            elif platform == "tiktok":
                tt_channel = scan_tiktok_channel(page)
                results["tiktok"] = {
                    "ok": True,
                    "logged_in": tt_channel is not None,
                    "channel": asdict(tt_channel) if tt_channel else None,
                }
                if tt_channel is None:
                    results["tiktok"]["hint"] = (
                        f"No logged-in TikTok nav-profile found at {page.url}. "
                        "Check --user-data-dir / --profile-directory or log in first."
                    )
        except Exception as exc:
            results[platform] = {"ok": False, "error": str(exc)}
        finally:
            try:
                page.close()
            except Exception:
                pass
    return results


def scan_all_channels(
    platforms: tuple[str, ...] = VALID_PLATFORMS,
    user_data_dir: str = "./chrome_profile",
    profile_directory: Optional[str] = None,
    cdp_url: Optional[str] = None,
    headless: bool = False,
) -> dict[str, Any]:
    """Scan all requested social media platforms in a shared Chrome profile."""
    with sync_playwright() as p:
        if cdp_url:
            browser = p.chromium.connect_over_cdp(cdp_url, no_defaults=True)
            context = browser.contexts[0]
            close_context = False
        else:
            launch_args = [f"--profile-directory={profile_directory}"] if profile_directory else []
            context = p.chromium.launch_persistent_context(
                user_data_dir=user_data_dir,
                headless=headless,
                channel="chrome",
                viewport={"width": 1440, "height": 900},
                args=launch_args,
            )
            close_context = True

        try:
            return scan_channels_in_context(context, platforms=platforms)
        finally:
            if close_context:
                context.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Scan YouTube & TikTok channels in a Chrome profile.")
    parser.add_argument("--platforms", nargs="+", choices=VALID_PLATFORMS, default=list(VALID_PLATFORMS), help="Platforms to scan.")
    parser.add_argument("--user-data-dir", default="./chrome_profile", help="Playwright persistent profile directory.")
    parser.add_argument("--profile-directory", default=None, help="Chrome sub-profile folder name (e.g. 'Default', 'Profile 1').")
    parser.add_argument("--cdp-url", default=None, help="Optional Chrome DevTools CDP URL (e.g. http://localhost:9222).")
    parser.add_argument("--headless", action="store_true", help="Run browser in headless mode.")
    parser.add_argument("--output", default=None, help="Optional JSON file path to save scan results.")
    args = parser.parse_args()

    results = scan_all_channels(
        platforms=tuple(args.platforms),
        user_data_dir=args.user_data_dir,
        profile_directory=args.profile_directory,
        cdp_url=args.cdp_url,
        headless=args.headless,
    )
    output_json = json.dumps(results, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(output_json, encoding="utf-8")
    print(output_json)


if __name__ == "__main__":
    main()
