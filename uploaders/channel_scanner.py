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

Cách 4 — Import trực tiếp trong Python:
  from uploaders.channel_scanner import scan_all_channels
  data = scan_all_channels(cdp_url="http://localhost:9222")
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


def _open_youtube_switch_account(page: Page) -> None:
    """Open YouTube home, click top-right avatar, and open Switch account submenu."""
    page.goto("https://www.youtube.com/", wait_until="domcontentloaded")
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


def _extract_current_youtube_studio_channel(page: Page, subscribers: str) -> YouTubeChannelInfo:
    """Open YouTube Studio -> Customization -> Profile and extract channel details."""
    studio_link = page.locator('ytd-multi-page-menu-renderer a[href*="studio.youtube.com"]').first
    studio_link.wait_for(state="visible", timeout=10000)
    studio_link.click()

    custom_link = page.locator('ytcp-navigation-drawer a[href*="/editing"]').first
    custom_link.wait_for(state="visible", timeout=30000)
    custom_link.click()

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
    page.goto("https://www.youtube.com/", wait_until="domcontentloaded")
    avatar_btn = page.locator("button#avatar-btn").first
    try:
        avatar_btn.wait_for(state="visible", timeout=20000)
    except Exception:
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

        channels.append(_extract_current_youtube_studio_channel(page, subscribers))

    return channels


def scan_tiktok_channel(page: Page) -> Optional[TikTokChannelInfo]:
    """Scan the logged-in TikTok profile via left sidebar Profile -> Edit profile modal."""
    page.goto("https://www.tiktok.com/", wait_until="domcontentloaded")
    nav_profile = page.locator('a[data-e2e="nav-profile"]').first
    login_btn = page.locator('[data-e2e="top-login-button"], button#header-login-button').first

    # Wait for either logged-in nav-profile (attached/visible) or login button
    try:
        page.locator('a[data-e2e="nav-profile"], [data-e2e="top-login-button"], button#header-login-button').first.wait_for(
            state="attached", timeout=25000
        )
    except Exception:
        return None

    if nav_profile.count() == 0:
        if login_btn.count() > 0:
            return None
        try:
            nav_profile.wait_for(state="attached", timeout=10000)
        except Exception:
            return None

    href = nav_profile.get_attribute("href")
    if href and "/@" in href:
        page.goto(f"https://www.tiktok.com{href}", wait_until="domcontentloaded")
    else:
        nav_btn = nav_profile.locator("button").first
        if nav_btn.count() > 0 and nav_btn.is_visible():
            nav_btn.click()
        else:
            nav_profile.click(force=True)

    edit_btn = page.locator('[data-e2e="edit-profile-entrance"]').first
    edit_btn.wait_for(state="visible", timeout=25000)

    profile_url = page.url
    following_count = _safe_text(page, '[data-e2e="following-count"]')
    followers_count = _safe_text(page, '[data-e2e="followers-count"]')
    likes_count = _safe_text(page, '[data-e2e="likes-count"]')

    edit_btn.click()
    modal = page.locator('[role="dialog"][data-e2e="edit-profile-popup"]').first
    modal.wait_for(state="visible", timeout=10000)

    info = TikTokChannelInfo(
        username=_safe_input_value(page, '[data-e2e="edit-profile-username-input"] input'),
        name=_safe_input_value(page, '[data-e2e="edit-profile-name-input"] input'),
        bio=_safe_input_value(page, 'textarea[data-e2e="edit-profile-bio-input"]'),
        profile_url=profile_url,
        profile_link=_safe_text(page, '[data-e2e="edit-profile-username-link"]'),
        avatar_url=_safe_attr(page, '[data-e2e="edit-profile-avatar"] img', "src") or "",
        following_count=following_count,
        followers_count=followers_count,
        likes_count=likes_count,
    )

    cancel_btn = modal.locator('[data-e2e="edit-profile-cancel"]').first
    if cancel_btn.count() > 0:
        cancel_btn.click()
        modal.wait_for(state="hidden", timeout=5000)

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
