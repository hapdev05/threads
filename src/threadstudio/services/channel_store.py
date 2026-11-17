"""Generic Social Channel domain model, persistent JSON store, and scanner registry."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import json
from pathlib import Path
from typing import Any, Protocol

from playwright.sync_api import BrowserContext

from ..core.config import project_root
from .browser_provider import BrowserProfile

PLATFORM_LABELS: dict[str, str] = {
    "youtube": "YouTube",
    "tiktok": "TikTok",
    "facebook": "Facebook",
    "instagram": "Instagram",
    "threads": "Threads",
}


def make_channel_uid(platform: str, account_id: str) -> str:
    return f"{platform.strip().lower()}:{account_id.strip()}"


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


@dataclass
class SocialChannel:
    """Generic social media channel/account bound to a single Donut profile."""

    platform: str
    account_id: str
    display_name: str
    profile_id: str
    provider_id: str = "camoufox"
    handle: str = ""
    avatar_url: str = ""
    status: str = "active"
    last_scanned_at: str = field(default_factory=now_iso)
    extra: dict[str, Any] = field(default_factory=dict)
    uid: str = ""

    def __post_init__(self) -> None:
        self.platform = self.platform.strip().lower()
        self.account_id = self.account_id.strip()
        if not self.uid:
            self.uid = make_channel_uid(self.platform, self.account_id)

    @property
    def platform_label(self) -> str:
        return PLATFORM_LABELS.get(self.platform, self.platform.capitalize())

    def to_dict(self) -> dict[str, Any]:
        return {
            "uid": self.uid,
            "platform": self.platform,
            "account_id": self.account_id,
            "display_name": self.display_name,
            "handle": self.handle,
            "avatar_url": self.avatar_url,
            "profile_id": self.profile_id,
            "provider_id": self.provider_id,
            "status": self.status,
            "last_scanned_at": self.last_scanned_at,
            "extra": dict(self.extra),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> SocialChannel:
        return cls(
            uid=str(raw.get("uid", "")),
            platform=str(raw.get("platform", "")),
            account_id=str(raw.get("account_id", "")),
            display_name=str(raw.get("display_name", "")),
            handle=str(raw.get("handle", "")),
            avatar_url=str(raw.get("avatar_url", "")),
            profile_id=str(raw.get("profile_id", "")),
            provider_id=str(raw.get("provider_id", "donut")),
            status=str(raw.get("status", "active")),
            last_scanned_at=str(raw.get("last_scanned_at", "")),
            extra=dict(raw.get("extra") or {}),
        )


class ChannelStore:
    """Persistent JSON store for scanned/managed social channels."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (project_root() / "user_data" / "channels.json")
        self._channels: dict[str, SocialChannel] = {}
        self.load()

    def load(self) -> list[SocialChannel]:
        if not self.path.exists():
            self._channels = {}
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            items = raw.get("channels", []) if isinstance(raw, dict) else []
            self._channels = {}
            for item in items:
                ch = SocialChannel.from_dict(item)
                if ch.uid and ch.account_id:
                    self._channels[ch.uid] = ch
        except Exception:
            self._channels = {}
        return self.list_channels()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "channels": [c.to_dict() for c in self._channels.values()],
        }
        self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def list_channels(
        self,
        *,
        platform: str | None = None,
        profile_id: str | None = None,
    ) -> list[SocialChannel]:
        items = list(self._channels.values())
        if platform and platform != "all":
            p = platform.strip().lower()
            items = [c for c in items if c.platform == p]
        if profile_id:
            items = [c for c in items if c.profile_id == profile_id]
        items.sort(key=lambda c: (c.platform, c.display_name.lower()))
        return items

    def upsert(self, channel: SocialChannel) -> SocialChannel:
        self._channels[channel.uid] = channel
        self.save()
        return channel

    def upsert_many(self, channels: list[SocialChannel]) -> int:
        for ch in channels:
            self._channels[ch.uid] = ch
        self.save()
        return len(channels)

    def remove(self, uid: str) -> bool:
        if uid in self._channels:
            del self._channels[uid]
            self.save()
            return True
        return False


# ---------------------------------------------------------------------------
# Generic Channel Scanner Registry (Plugin Hook)
# ---------------------------------------------------------------------------


class ChannelScanner(Protocol):
    """Interface that platform-specific channel scanners must implement."""

    platform: str

    def scan(self, context: BrowserContext, profile: BrowserProfile) -> list[SocialChannel]:
        """Inspect the open BrowserContext and return discovered channels."""
        ...


_SCANNER_REGISTRY: dict[str, ChannelScanner] = {}


def register_scanner(scanner: ChannelScanner) -> None:
    """Register a platform scanner (e.g. youtube, tiktok, facebook, instagram)."""
    _SCANNER_REGISTRY[scanner.platform.strip().lower()] = scanner


def get_scanner(platform: str) -> ChannelScanner | None:
    return _SCANNER_REGISTRY.get(platform.strip().lower())


def list_registered_scanners() -> list[str]:
    return sorted(_SCANNER_REGISTRY.keys())
