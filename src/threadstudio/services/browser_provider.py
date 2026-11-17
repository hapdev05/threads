"""Generic BrowserProvider abstraction so UI and uploaders stay browser-agnostic."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol, TypeVar

from playwright.sync_api import BrowserContext

T = TypeVar("T")


@dataclass
class BrowserProfile:
    """Unified profile representation across Camoufox, Donut, and future browsers."""

    id: str
    name: str
    provider_id: str
    is_running: bool = False
    proxy_label: str = "Direct"
    last_launch: int | None = None
    os_name: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


class BrowserProvider(Protocol):
    """Contract implemented by every browser backend (Camoufox, Donut, Chrome, etc.)."""

    provider_id: str
    display_name: str
    supports_profile_crud: bool

    def list_profiles(self) -> list[BrowserProfile]:
        ...

    def start_profile(self, profile_id: str, *, headless: bool = False) -> None:
        ...

    def kill_profile(self, profile_id: str) -> None:
        ...

    def run_in_session(
        self,
        profile_id: str,
        task: Callable[[BrowserContext], T],
        *,
        auto_start: bool = True,
        headless: bool = False,
    ) -> T:
        ...


_PROVIDERS: dict[str, BrowserProvider] = {}


def register_provider(provider: BrowserProvider) -> None:
    _PROVIDERS[provider.provider_id] = provider


def get_provider(provider_id: str) -> BrowserProvider | None:
    return _PROVIDERS.get(provider_id)


def list_providers() -> list[BrowserProvider]:
    return list(_PROVIDERS.values())
