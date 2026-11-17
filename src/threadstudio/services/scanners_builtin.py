"""Built-in ChannelScanner adapters wrapping uploaders/channel_scanner.py."""
from __future__ import annotations

import sys
from typing import Any

from playwright.sync_api import BrowserContext

from ..core.config import project_root
from .browser_provider import BrowserProfile
from .channel_store import SocialChannel, register_scanner


def _import_context_scanner():
    root_str = str(project_root())
    if root_str not in sys.path:
        sys.path.insert(0, root_str)
    from uploaders.channel_scanner import scan_channels_in_context  # noqa: E402

    return scan_channels_in_context


def _map_youtube_channels(raw_channels: list[dict[str, Any]], profile: BrowserProfile) -> list[SocialChannel]:
    mapped: list[SocialChannel] = []
    for ch in raw_channels:
        account_id = (ch.get("channel_id") or ch.get("handle") or ch.get("name") or "").strip()
        if not account_id:
            continue
        mapped.append(
            SocialChannel(
                platform="youtube",
                account_id=account_id,
                display_name=(ch.get("name") or account_id).strip(),
                handle=(ch.get("handle") or "").strip(),
                avatar_url=(ch.get("avatar_url") or "").strip(),
                profile_id=profile.id,
                provider_id=profile.provider_id,
                extra={
                    "description": ch.get("description", ""),
                    "channel_url": ch.get("channel_url", ""),
                    "banner_url": ch.get("banner_url"),
                    "contact_email": ch.get("contact_email", ""),
                    "subscribers": ch.get("subscribers", ""),
                },
            )
        )
    return mapped


def _map_tiktok_channel(raw_ch: dict[str, Any] | None, profile: BrowserProfile) -> list[SocialChannel]:
    if not raw_ch:
        return []
    username = (raw_ch.get("username") or "").strip().lstrip("@")
    if not username:
        return []
    return [
        SocialChannel(
            platform="tiktok",
            account_id=username,
            display_name=(raw_ch.get("name") or username).strip(),
            handle=f"@{username}",
            avatar_url=(raw_ch.get("avatar_url") or "").strip(),
            profile_id=profile.id,
            provider_id=profile.provider_id,
            extra={
                "bio": raw_ch.get("bio", ""),
                "profile_url": raw_ch.get("profile_url", ""),
                "profile_link": raw_ch.get("profile_link", ""),
                "following_count": raw_ch.get("following_count", ""),
                "followers_count": raw_ch.get("followers_count", ""),
                "likes_count": raw_ch.get("likes_count", ""),
            },
        )
    ]


def scan_profile_with_uploaders(
    context: BrowserContext,
    profile: BrowserProfile,
    platforms: tuple[str, ...] = ("youtube", "tiktok"),
) -> tuple[list[SocialChannel], list[str]]:
    """Run uploaders.channel_scanner once over a single BrowserContext for selected platforms."""
    scan_channels_in_context = _import_context_scanner()
    raw = scan_channels_in_context(context, platforms=platforms)

    found: list[SocialChannel] = []
    errors: list[str] = []

    if "youtube" in raw:
        yt = raw["youtube"]
        if yt.get("ok"):
            found.extend(_map_youtube_channels(yt.get("channels") or [], profile))
        else:
            errors.append(f"{profile.name} [YouTube]: {yt.get('error', 'Unknown error')}")

    if "tiktok" in raw:
        tt = raw["tiktok"]
        if tt.get("ok"):
            found.extend(_map_tiktok_channel(tt.get("channel"), profile))
        else:
            errors.append(f"{profile.name} [TikTok]: {tt.get('error', 'Unknown error')}")

    return found, errors


class YouTubeChannelScanner:
    platform = "youtube"

    def scan(self, context: BrowserContext, profile: BrowserProfile) -> list[SocialChannel]:
        found, errors = scan_profile_with_uploaders(context, profile, platforms=("youtube",))
        if errors:
            raise RuntimeError("; ".join(errors))
        return found


class TikTokChannelScanner:
    platform = "tiktok"

    def scan(self, context: BrowserContext, profile: BrowserProfile) -> list[SocialChannel]:
        found, errors = scan_profile_with_uploaders(context, profile, platforms=("tiktok",))
        if errors:
            raise RuntimeError("; ".join(errors))
        return found


def register_builtin_scanners() -> None:
    register_scanner(YouTubeChannelScanner())
    register_scanner(TikTokChannelScanner())


register_builtin_scanners()
