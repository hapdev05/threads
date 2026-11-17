"""Generic BrowserProvider abstraction so UI and uploaders stay browser-agnostic."""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
from typing import Any, Callable, Protocol, TypeVar

from playwright.sync_api import BrowserContext

T = TypeVar("T")
_DOTENV_LOADED = False


def load_dotenv_if_present(dotenv_path: Path | None = None) -> None:
    """Load simple KEY=VALUE lines from project .env without overriding existing env vars."""
    global _DOTENV_LOADED
    if _DOTENV_LOADED and dotenv_path is None:
        return
    path = dotenv_path or (Path(__file__).resolve().parents[3] / ".env")
    if path.is_file():
        try:
            for raw_line in path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip().strip("'\"")
                if key:
                    os.environ.setdefault(key, val)
        except Exception:
            pass
    if dotenv_path is None:
        _DOTENV_LOADED = True


def resolve_browser_headless(default: bool = False) -> bool:
    """Resolve browser headless mode from BROWSER_HEADLESS (or HEADLESS) env var."""
    load_dotenv_if_present()
    raw = os.environ.get("BROWSER_HEADLESS")
    if raw is None or not raw.strip():
        raw = os.environ.get("HEADLESS")
    if raw is None or not raw.strip():
        return default
    norm = raw.strip().lower()
    if norm in ("1", "true", "yes", "on"):
        return True
    if norm in ("0", "false", "no", "off"):
        return False
    return default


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

    def start_profile(self, profile_id: str, *, headless: bool | None = None) -> None:
        ...

    def kill_profile(self, profile_id: str) -> None:
        ...

    def run_in_session(
        self,
        profile_id: str,
        task: Callable[[BrowserContext], T],
        *,
        auto_start: bool = True,
        headless: bool | None = None,
    ) -> T:
        ...


_PROVIDERS: dict[str, BrowserProvider] = {}


def register_provider(provider: BrowserProvider) -> None:
    _PROVIDERS[provider.provider_id] = provider


def get_provider(provider_id: str) -> BrowserProvider | None:
    return _PROVIDERS.get(provider_id)


def list_providers() -> list[BrowserProvider]:
    return list(_PROVIDERS.values())
