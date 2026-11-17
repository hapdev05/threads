"""Client for Donut Browser Local REST API & Playwright CDP attachment."""
from __future__ import annotations

from dataclasses import dataclass, field
import re
import subprocess
from typing import Any

import requests


class DonutError(RuntimeError):
    """Base error raised by Donut Browser API operations."""


class DonutConnectionError(DonutError):
    """Raised when Donut Browser local API server is unreachable."""


class DonutAuthError(DonutError):
    """Raised when Donut API key is missing or rejected (401/403)."""


class DonutPlanRequiredError(DonutError):
    """Raised when an endpoint requires a Pro/Team/Enterprise plan (HTTP 402)."""


@dataclass
class DonutProxy:
    id: str
    name: str
    proxy_type: str = ""
    host: str = ""
    port: int | None = None

    @property
    def display_label(self) -> str:
        if self.host and self.port:
            scheme = f"{self.proxy_type}://" if self.proxy_type else ""
            return f"{scheme}{self.host}:{self.port}"
        return self.name or self.id

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> DonutProxy:
        settings = raw.get("proxy_settings") or {}
        return cls(
            id=str(raw.get("id", "")),
            name=str(raw.get("name", "")),
            proxy_type=str(settings.get("proxy_type", "")),
            host=str(settings.get("host", "")),
            port=settings.get("port"),
        )


@dataclass
class DonutProfile:
    id: str
    name: str
    browser: str = "wayfern"
    version: str = ""
    proxy_id: str | None = None
    process_id: int | None = None
    last_launch: int | None = None
    is_running: bool = False
    tags: list[str] = field(default_factory=list)
    fingerprint_os: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> DonutProfile:
        return cls(
            id=str(raw.get("id", "")),
            name=str(raw.get("name", "")),
            browser=str(raw.get("browser", "wayfern")),
            version=str(raw.get("version", "")),
            proxy_id=raw.get("proxy_id"),
            process_id=raw.get("process_id"),
            last_launch=raw.get("last_launch"),
            is_running=bool(raw.get("is_running", False)),
            tags=list(raw.get("tags") or []),
            fingerprint_os=str(raw.get("fingerprint_os", "")),
            raw=raw,
        )


@dataclass
class DonutLaunchResult:
    profile_id: str
    remote_debugging_port: int
    headless: bool = False
    attached: bool = False

    @property
    def cdp_url(self) -> str:
        return f"http://127.0.0.1:{self.remote_debugging_port}"


class DonutClient:
    """Thin wrapper around Donut Browser Local REST API (default 127.0.0.1:10108)."""

    def __init__(self, base_url: str = "http://127.0.0.1:10108", api_key: str = "") -> None:
        self.base_url = (base_url or "http://127.0.0.1:10108").strip().rstrip("/")
        self.api_key = (api_key or "").strip()

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        timeout: float = 15.0,
    ) -> Any:
        url = f"{self.base_url}{path}"
        try:
            resp = requests.request(
                method,
                url,
                headers=self._headers(),
                json=json_body,
                timeout=timeout,
            )
        except requests.RequestException as exc:
            raise DonutConnectionError(
                f"Không thể kết nối Donut Browser API tại {self.base_url}. "
                "Hãy kiểm tra app Donut đã mở và bật Local API Server chưa."
            ) from exc

        if resp.status_code in (401, 403):
            raise DonutAuthError("Token Donut API không hợp lệ hoặc bị thiếu (401/403).")
        if resp.status_code == 402:
            raise DonutPlanRequiredError(
                "Tính năng Start/Kill Profile qua API yêu cầu gói Donut Pro/Team/Enterprise (HTTP 402). "
                "Vui lòng bật/tắt profile thủ công trực tiếp trên ứng dụng Donut Browser."
            )
        if not resp.ok:
            detail = resp.text.strip()
            raise DonutError(f"Donut API lỗi {resp.status_code}: {detail or resp.reason}")

        if not resp.content:
            return {}
        return resp.json()

    def list_profiles(self) -> list[DonutProfile]:
        data = self._request("GET", "/v1/profiles", timeout=10.0)
        items = data.get("profiles", []) if isinstance(data, dict) else []
        return [DonutProfile.from_dict(p) for p in items]

    def list_proxies(self) -> dict[str, DonutProxy]:
        data = self._request("GET", "/v1/proxies", timeout=10.0)
        items = data if isinstance(data, list) else data.get("proxies", [])
        proxies: dict[str, DonutProxy] = {}
        for item in items:
            proxy = DonutProxy.from_dict(item)
            if proxy.id:
                proxies[proxy.id] = proxy
        return proxies

    def start_profile(
        self,
        profile_id: str,
        *,
        headless: bool = False,
        url: str | None = None,
    ) -> DonutLaunchResult:
        payload: dict[str, Any] = {"headless": headless}
        if url:
            payload["url"] = url
        data = self._request("POST", f"/v1/profiles/{profile_id}/run", json_body=payload, timeout=30.0)
        return DonutLaunchResult(
            profile_id=str(data.get("profile_id", profile_id)),
            remote_debugging_port=int(data["remote_debugging_port"]),
            headless=bool(data.get("headless", headless)),
            attached=bool(data.get("attached", False)),
        )

    def kill_profile(self, profile_id: str) -> None:
        self._request("POST", f"/v1/profiles/{profile_id}/kill", timeout=15.0)

    @staticmethod
    def find_cdp_port_for_pid(pid: int | None) -> int | None:
        """Best-effort lookup of --remote-debugging-port for a running profile process."""
        if not pid:
            return None
        try:
            out = subprocess.check_output(
                ["ps", "-p", str(pid), "-o", "command="],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=3,
            )
            match = re.search(r"--remote-debugging-port=(\d+)", out)
            if match:
                return int(match.group(1))
        except Exception:
            return None
        return None

    def resolve_cdp_url(self, profile: DonutProfile, *, headless: bool = False) -> str:
        """Return a CDP URL for a profile, starting it only when not already running."""
        if profile.is_running:
            local_port = self.find_cdp_port_for_pid(profile.process_id)
            if local_port:
                return f"http://127.0.0.1:{local_port}"
            # Fall back to /run which returns attached=true + port on Pro plans
            res = self.start_profile(profile.id, headless=headless)
            return res.cdp_url

        res = self.start_profile(profile.id, headless=headless)
        return res.cdp_url

    @staticmethod
    def connect_playwright(cdp_url: str):
        """Attach Playwright sync API to an already-running Donut profile over CDP."""
        from playwright.sync_api import sync_playwright

        pw = sync_playwright().start()
        try:
            browser = pw.chromium.connect_over_cdp(cdp_url, no_defaults=True)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            page = context.pages[0] if context.pages else context.new_page()
            return pw, browser, context, page
        except Exception:
            pw.stop()
            raise
