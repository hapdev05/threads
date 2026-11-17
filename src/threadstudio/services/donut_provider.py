"""Donut Browser adapter implementing the generic BrowserProvider interface."""
from __future__ import annotations

from typing import Callable, TypeVar

from playwright.sync_api import BrowserContext, sync_playwright

from ..core.config import AppSettings
from .browser_provider import BrowserProfile, resolve_browser_headless
from .donut_client import DonutClient, DonutProfile

T = TypeVar("T")


class DonutProvider:
    """BrowserProvider backed by Donut Browser's local REST API & CDP."""

    provider_id = "donut"
    display_name = "Donut Browser (CDP)"
    supports_profile_crud = False

    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings

    def client(self) -> DonutClient:
        return DonutClient(
            base_url=self.settings.donut_api_host,
            api_key=self.settings.donut_api_key,
        )

    def list_profiles(self) -> list[BrowserProfile]:
        cli = self.client()
        raw_profiles = cli.list_profiles()
        try:
            proxies = cli.list_proxies()
        except Exception:
            proxies = {}

        result: list[BrowserProfile] = []
        for p in raw_profiles:
            proxy_label = "Direct"
            if p.proxy_id and p.proxy_id in proxies:
                proxy_label = proxies[p.proxy_id].display_label
            elif p.proxy_id:
                proxy_label = p.proxy_id[:8]

            result.append(
                BrowserProfile(
                    id=p.id,
                    name=p.name,
                    provider_id=self.provider_id,
                    is_running=p.is_running,
                    proxy_label=proxy_label,
                    last_launch=p.last_launch,
                    os_name=p.fingerprint_os,
                    raw={"donut_profile": p},
                )
            )
        return result

    def start_profile(self, profile_id: str, *, headless: bool | None = None) -> None:
        resolved = resolve_browser_headless(default=False) if headless is None else headless
        self.client().start_profile(profile_id, headless=resolved)

    def kill_profile(self, profile_id: str) -> None:
        self.client().kill_profile(profile_id)

    def run_in_session(
        self,
        profile_id: str,
        task: Callable[[BrowserContext], T],
        *,
        auto_start: bool = True,
        headless: bool | None = None,
    ) -> T:
        cli = self.client()
        profiles = {p.id: p for p in cli.list_profiles()}
        donut_prof: DonutProfile | None = profiles.get(profile_id)
        if donut_prof is None:
            raise KeyError(f"Không tìm thấy Donut profile: {profile_id}")

        if not donut_prof.is_running and not auto_start:
            raise RuntimeError(f"Donut profile '{donut_prof.name}' chưa chạy.")

        resolved = resolve_browser_headless(default=False) if headless is None else headless
        cdp_url = cli.resolve_cdp_url(donut_prof, headless=resolved)
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(cdp_url, no_defaults=True)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            return task(context)
