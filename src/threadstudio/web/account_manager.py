"""Headless Browser Profile & Channel Scan orchestrator for the Web Portal (0% PyQt6)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
import logging
from pathlib import Path
import threading
from typing import Any, Callable
from urllib.parse import urlparse

from playwright.sync_api import BrowserContext

from ..core.config import AppSettings
from ..services import scanners_builtin as _scanners_builtin  # noqa: F401 - ensures built-in scanners register
from ..services.browser_provider import (
    BrowserProfile,
    BrowserProvider,
    get_provider,
    list_providers,
    resolve_browser_headless,
)
from ..services.camoufox_provider import CamoufoxProvider, mask_proxy_label
from ..services.channel_store import (
    PLATFORM_LABELS,
    SocialChannel,
    get_scanner,
    list_registered_scanners,
)
from ..services.scanners_builtin import scan_profile_with_uploaders

logger = logging.getLogger("threadstudio.web.accounts")


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def mask_secret(secret: str) -> str:
    clean = (secret or "").strip()
    if not clean:
        return ""
    if len(clean) <= 6:
        return "••••"
    return f"••••{clean[-4:]}"


def validate_open_url(raw_url: str | None) -> str | None:
    if not raw_url or not raw_url.strip():
        return None
    cleaned = raw_url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("URL mở kèm phải bắt đầu bằng http:// hoặc https://")
    return cleaned


def serialize_profile(prof: BrowserProfile) -> dict[str, Any]:
    raw_proxy = (prof.proxy_label or "").strip()
    has_proxy = bool(raw_proxy and raw_proxy.lower() != "direct")
    return {
        "id": prof.id,
        "name": prof.name,
        "provider_id": prof.provider_id,
        "is_running": bool(prof.is_running),
        "proxy_label": mask_proxy_label(raw_proxy) if prof.provider_id == "camoufox" else (raw_proxy or "Direct"),
        "has_proxy": has_proxy,
        "last_launch": prof.last_launch,
        "os_name": prof.os_name or "",
        "is_threads_profile": prof.provider_id == "camoufox" and prof.name.strip().lower() == "threads",
    }


@dataclass
class ScanState:
    scanning: bool = False
    provider_id: str = "camoufox"
    platforms: list[str] = field(default_factory=list)
    total_profiles: int = 0
    completed_profiles: int = 0
    progress_pct: float = 0.0
    found_count: int = 0
    status_text: str = ""
    logs: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    started_at: str = ""
    finished_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "scanning": self.scanning,
            "provider_id": self.provider_id,
            "platforms": list(self.platforms),
            "total_profiles": self.total_profiles,
            "completed_profiles": self.completed_profiles,
            "progress_pct": round(self.progress_pct, 1),
            "found_count": self.found_count,
            "status_text": self.status_text,
            "logs": list(self.logs),
            "errors": list(self.errors),
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }


ProfileScanFn = Callable[
    [BrowserProvider, BrowserProfile, tuple[str, ...]],
    tuple[list[SocialChannel], list[str]],
]


def default_scan_profile(
    provider: BrowserProvider,
    profile: BrowserProfile,
    platforms: tuple[str, ...],
) -> tuple[list[SocialChannel], list[str]]:
    """Run platform scanners inside the profile's BrowserContext, respecting .env BROWSER_HEADLESS."""

    def _task(context: BrowserContext) -> tuple[list[SocialChannel], list[str]]:
        ch_list: list[SocialChannel] = []
        errs: list[str] = []
        if set(platforms) <= {"youtube", "tiktok"}:
            found_u, errs_u = scan_profile_with_uploaders(context, profile, platforms=platforms)
            ch_list.extend(found_u)
            errs.extend(errs_u)
        else:
            for plat in platforms:
                scanner = get_scanner(plat)
                if scanner is None:
                    continue
                try:
                    ch_list.extend(scanner.scan(context, profile))
                except Exception as exc:
                    errs.append(f"{profile.name} [{plat}]: {exc}")
        return ch_list, errs

    return provider.run_in_session(profile.id, _task, auto_start=True, headless=None)


class AccountManager:
    """Thread-safe coordinator for BrowserProviders, Donut config, and concurrent channel scanning."""

    def __init__(
        self,
        settings: AppSettings,
        *,
        settings_path: Path | None = None,
        on_channels_discovered: Callable[[list[SocialChannel]], None] | None = None,
        emit_event: Callable[[str, dict[str, Any]], None] | None = None,
        providers_map: dict[str, BrowserProvider] | None = None,
        scan_profile_fn: ProfileScanFn = default_scan_profile,
    ) -> None:
        self.settings = settings
        self._settings_path = settings_path
        self._on_channels_discovered = on_channels_discovered or (lambda _chs: None)
        self._emit = emit_event or (lambda _ev, _data: None)
        self._providers_map = providers_map
        self._scan_profile_fn = scan_profile_fn

        self._lock = threading.Lock()
        self._known_profiles: dict[str, dict[str, Any]] = {}
        self._scan = ScanState()
        self._bg_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="web-acct")

    def bind_callbacks(
        self,
        *,
        on_channels_discovered: Callable[[list[SocialChannel]], None] | None = None,
        emit_event: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> None:
        if on_channels_discovered is not None:
            self._on_channels_discovered = on_channels_discovered
        if emit_event is not None:
            self._emit = emit_event

    # ------------------------------------------------------------------
    # Provider Resolution & Lifecycle
    # ------------------------------------------------------------------

    def _all_providers(self) -> list[BrowserProvider]:
        if self._providers_map is not None:
            return list(self._providers_map.values())
        return list_providers()

    def _resolve_provider(self, provider_id: str | None = None) -> BrowserProvider:
        pid = (provider_id or self.settings.browser_provider or "camoufox").strip().lower()
        if self._providers_map is not None:
            prov = self._providers_map.get(pid)
            if prov is None and self._providers_map:
                prov = next(iter(self._providers_map.values()))
            if prov is None:
                raise KeyError(f"Không tìm thấy BrowserProvider '{pid}'.")
            return prov

        prov = get_provider(pid)
        if prov is None:
            all_provs = list_providers()
            if not all_provs:
                raise KeyError(f"Không tìm thấy BrowserProvider '{pid}'.")
            prov = get_provider("camoufox") or all_provs[0]
        return prov

    def shutdown(self) -> None:
        self._bg_executor.shutdown(wait=False, cancel_futures=False)
        for prov in self._all_providers():
            kill_all = getattr(prov, "kill_all", None)
            if callable(kill_all):
                try:
                    kill_all()
                except Exception:
                    pass

    # ------------------------------------------------------------------
    # Settings & Provider Metadata
    # ------------------------------------------------------------------

    def get_settings_payload(self) -> dict[str, Any]:
        provs = [
            {
                "id": p.provider_id,
                "name": p.display_name,
                "supports_profile_crud": bool(p.supports_profile_crud),
            }
            for p in self._all_providers()
        ]
        active_id = self.settings.browser_provider
        if provs and not any(p["id"] == active_id for p in provs):
            active_id = provs[0]["id"]

        scanners = list_registered_scanners()
        return {
            "browser_provider": active_id,
            "browser_headless": resolve_browser_headless(default=False),
            "providers": provs,
            "donut_api_host": self.settings.donut_api_host,
            "has_donut_api_key": bool(self.settings.donut_api_key.strip()),
            "donut_api_key_masked": mask_secret(self.settings.donut_api_key),
            "scanners": scanners,
            "platform_labels": dict(PLATFORM_LABELS),
        }

    def update_settings(
        self,
        *,
        browser_provider: str | None = None,
        donut_api_host: str | None = None,
        donut_api_key: str | None = None,
        clear_donut_api_key: bool = False,
    ) -> dict[str, Any]:
        changed = False
        if browser_provider is not None:
            pid = browser_provider.strip().lower()
            prov = self._resolve_provider(pid)
            if self.settings.browser_provider != prov.provider_id:
                self.settings.browser_provider = prov.provider_id
                changed = True

        if donut_api_host is not None:
            host = donut_api_host.strip() or "http://127.0.0.1:10108"
            parsed = urlparse(host)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ValueError("Donut API Host không hợp lệ (ví dụ đúng: http://127.0.0.1:10108).")
            if self.settings.donut_api_host != host:
                self.settings.donut_api_host = host
                changed = True

        if clear_donut_api_key:
            if self.settings.donut_api_key:
                self.settings.donut_api_key = ""
                changed = True
        elif donut_api_key is not None and donut_api_key.strip():
            if self.settings.donut_api_key != donut_api_key.strip():
                self.settings.donut_api_key = donut_api_key.strip()
                changed = True

        if changed:
            self.settings.save(self._settings_path)

        snap = self.list_profiles_snapshot(self.settings.browser_provider)
        self._emit("profiles_updated", snap)
        return {
            "settings": self.get_settings_payload(),
            "profiles_snapshot": snap,
        }

    # ------------------------------------------------------------------
    # Browser Profiles Operations (Blocking — invoke via asyncio.to_thread)
    # ------------------------------------------------------------------

    def _refresh_local_camoufox_cache(self) -> None:
        """Keep local Camoufox profile names cached even when Donut is active (0 network cost)."""
        for prov in self._all_providers():
            if prov.provider_id == "camoufox":
                try:
                    local_profs = prov.list_profiles()
                except Exception:
                    return
                with self._lock:
                    stale = [k for k in self._known_profiles if k.startswith("camoufox:")]
                    for k in stale:
                        del self._known_profiles[k]
                    for p in local_profs:
                        self._known_profiles[f"camoufox:{p.id}"] = {
                            "id": p.id,
                            "name": p.name,
                            "provider_id": "camoufox",
                            "is_running": bool(p.is_running),
                        }

    def list_profiles_snapshot(self, provider_id: str | None = None) -> dict[str, Any]:
        prov = self._resolve_provider(provider_id)
        if prov.provider_id != "camoufox":
            self._refresh_local_camoufox_cache()

        try:
            profiles = prov.list_profiles()
            dtos = [serialize_profile(p) for p in profiles]
            with self._lock:
                prefix = f"{prov.provider_id}:"
                for k in [key for key in self._known_profiles if key.startswith(prefix)]:
                    del self._known_profiles[k]
                for p in profiles:
                    self._known_profiles[f"{prov.provider_id}:{p.id}"] = {
                        "id": p.id,
                        "name": p.name,
                        "provider_id": prov.provider_id,
                        "is_running": bool(p.is_running),
                    }
                names_map = dict(self._known_profiles)

            running_cnt = sum(1 for p in profiles if p.is_running)
            return {
                "provider_id": prov.provider_id,
                "provider_name": prov.display_name,
                "supports_profile_crud": bool(prov.supports_profile_crud),
                "online": True,
                "error": "",
                "running_count": running_cnt,
                "profiles": dtos,
                "all_profile_names": names_map,
            }
        except Exception as exc:
            with self._lock:
                names_map = dict(self._known_profiles)
            return {
                "provider_id": prov.provider_id,
                "provider_name": prov.display_name,
                "supports_profile_crud": bool(prov.supports_profile_crud),
                "online": False,
                "error": str(exc),
                "running_count": 0,
                "profiles": [],
                "all_profile_names": names_map,
            }

    def create_profile(
        self,
        name: str,
        *,
        proxy: str = "",
        os_name: str = "macos",
        provider_id: str | None = None,
    ) -> dict[str, Any]:
        prov = self._resolve_provider(provider_id)
        if not prov.supports_profile_crud or not hasattr(prov, "create_profile"):
            raise ValueError(f"Browser engine '{prov.display_name}' không hỗ trợ tạo profile trực tiếp qua API.")
        created: BrowserProfile = prov.create_profile(name, proxy=proxy, os_name=os_name)  # type: ignore[attr-defined]
        snap = self.list_profiles_snapshot(prov.provider_id)
        self._emit("profiles_updated", snap)
        return serialize_profile(created)

    def update_profile(
        self,
        profile_id: str,
        *,
        name: str | None = None,
        proxy: str | None = None,
        os_name: str | None = None,
        provider_id: str | None = None,
    ) -> dict[str, Any]:
        prov = self._resolve_provider(provider_id)
        if not prov.supports_profile_crud or not hasattr(prov, "update_profile"):
            raise ValueError(f"Browser engine '{prov.display_name}' không hỗ trợ chỉnh sửa profile trực tiếp qua API.")
        updated: BrowserProfile = prov.update_profile(  # type: ignore[attr-defined]
            profile_id,
            name=name,
            proxy=proxy,
            os_name=os_name,
        )
        snap = self.list_profiles_snapshot(prov.provider_id)
        self._emit("profiles_updated", snap)
        return serialize_profile(updated)

    def start_profile(
        self,
        profile_id: str,
        *,
        provider_id: str | None = None,
        open_url: str | None = None,
        headless: bool | None = None,
    ) -> dict[str, Any]:
        prov = self._resolve_provider(provider_id)
        clean_url = validate_open_url(open_url)

        was_headless = (
            prov.is_running_headless(profile_id)
            if hasattr(prov, "is_running_headless")
            else None
        )

        # headless=None follows BROWSER_HEADLESS from .env; headless=False forces headed
        # (and restarts from headless -> headed for Camoufox).
        prov.start_profile(profile_id, headless=headless)
        restarted_headed = bool(headless is False and was_headless is True)

        if clean_url:
            def _open_page(ctx: BrowserContext) -> None:
                page = None
                if ctx.pages:
                    first_url = (getattr(ctx.pages[0], "url", "") or "").strip().lower()
                    if first_url in ("", "about:blank"):
                        page = ctx.pages[0]
                if page is None:
                    page = ctx.new_page()
                page.goto(clean_url, wait_until="domcontentloaded", timeout=30_000)
                if hasattr(page, "bring_to_front"):
                    try:
                        page.bring_to_front()
                    except Exception:
                        pass

            prov.run_in_session(profile_id, _open_page, auto_start=True, headless=headless)

        actual_headless = (
            prov.is_running_headless(profile_id)
            if hasattr(prov, "is_running_headless")
            else None
        )
        effective_headless = (
            actual_headless
            if actual_headless is not None
            else (resolve_browser_headless(default=False) if headless is None else bool(headless))
        )

        snap = self.list_profiles_snapshot(prov.provider_id)
        self._emit("profiles_updated", snap)
        found = next((p for p in snap["profiles"] if p["id"] == profile_id), {"id": profile_id, "is_running": True})
        return {
            "ok": True,
            "profile": found,
            "opened_url": clean_url or "",
            "browser_headless": effective_headless,
            "restarted_headed": restarted_headed,
        }

    def kill_profile(self, profile_id: str, *, provider_id: str | None = None) -> dict[str, Any]:
        prov = self._resolve_provider(provider_id)
        prov.kill_profile(profile_id)
        snap = self.list_profiles_snapshot(prov.provider_id)
        self._emit("profiles_updated", snap)
        found = next((p for p in snap["profiles"] if p["id"] == profile_id), {"id": profile_id, "is_running": False})
        return {"ok": True, "profile": found}

    def delete_profile(self, profile_id: str, *, provider_id: str | None = None) -> None:
        prov = self._resolve_provider(provider_id)
        if not prov.supports_profile_crud or not hasattr(prov, "delete_profile"):
            raise ValueError(f"Browser engine '{prov.display_name}' không hỗ trợ xóa profile qua API.")
        prov.delete_profile(profile_id)  # type: ignore[attr-defined]
        with self._lock:
            self._known_profiles.pop(f"{prov.provider_id}:{profile_id}", None)
        snap = self.list_profiles_snapshot(prov.provider_id)
        self._emit("profiles_updated", snap)

    def open_threads_login(self) -> dict[str, Any]:
        """Ensure Camoufox 'threads' profile exists and open threads.com/login in headed mode."""
        prov = self._resolve_provider("camoufox")
        if prov.provider_id != "camoufox":
            raise RuntimeError("Chưa đăng ký CamoufoxProvider để mở phiên đăng nhập Threads.")

        existing = next(
            (p for p in prov.list_profiles() if p.name.strip().lower() == "threads"),
            None,
        )
        if existing is None:
            if not hasattr(prov, "create_profile"):
                raise RuntimeError("CamoufoxProvider không hỗ trợ tạo profile 'threads'.")
            existing = prov.create_profile("threads", os_name="macos")  # type: ignore[attr-defined]

        res = self.start_profile(
            existing.id,
            provider_id="camoufox",
            open_url="https://www.threads.com/login",
            headless=False,
        )
        restarted_headed = bool(res.get("restarted_headed"))
        msg = (
            "Đã khởi động lại profile 'threads' sang chế độ hiển thị để đăng nhập Threads. Đăng nhập xong bạn có thể bấm Kill để lưu phiên."
            if restarted_headed
            else "Đã mở trình duyệt đăng nhập Threads (profile 'threads'). Đăng nhập xong bạn có thể bấm Kill để lưu phiên."
        )
        return {
            "ok": True,
            "profile": res["profile"],
            "browser_headless": False,
            "restarted_headed": restarted_headed,
            "message": msg,
        }

    # ------------------------------------------------------------------
    # Multi-Threaded Channel Scanning
    # ------------------------------------------------------------------

    def get_scan_state(self) -> dict[str, Any]:
        with self._lock:
            return self._scan.to_dict()

    def start_scan(
        self,
        *,
        provider_id: str | None = None,
        profile_ids: list[str] | None = None,
        platforms: list[str] | None = None,
        concurrency: int = 2,
    ) -> dict[str, Any]:
        prov = self._resolve_provider(provider_id)
        registered = set(list_registered_scanners())
        req_platforms = [p.strip().lower() for p in (platforms or list(registered)) if p.strip()]
        valid_platforms = [p for p in req_platforms if p in registered]
        if not valid_platforms:
            raise ValueError("Vui lòng chọn ít nhất 1 nền tảng hợp lệ để quét (YouTube / TikTok).")

        all_profiles = prov.list_profiles()
        if not all_profiles:
            raise ValueError("Chưa có Browser Profile nào. Hãy tạo Profile mới hoặc kiểm tra kết nối trước khi quét.")

        by_id = {p.id: p for p in all_profiles}
        if not profile_ids or "__all_profiles__" in profile_ids:
            targets = list(all_profiles)
        elif "__all_running__" in profile_ids:
            targets = [p for p in all_profiles if p.is_running]
            if not targets:
                raise ValueError("Hiện không có profile nào đang chạy. Hãy chọn 'Tất cả profile hiện có' hoặc bật profile trước.")
        else:
            targets = [by_id[pid] for pid in profile_ids if pid in by_id]
            if not targets:
                raise ValueError("Không tìm thấy các profile đã chọn để quét.")

        max_workers = min(max(1, min(8, int(concurrency))), len(targets))

        with self._lock:
            if self._scan.scanning:
                raise RuntimeError("Đang có một tiến trình quét kênh đang chạy. Vui lòng đợi hoàn tất.")
            self._scan = ScanState(
                scanning=True,
                provider_id=prov.provider_id,
                platforms=valid_platforms,
                total_profiles=len(targets),
                completed_profiles=0,
                progress_pct=0.0,
                found_count=0,
                status_text=f"Chuẩn bị quét {len(targets)} profile ({max_workers} luồng)...",
                logs=[
                    f"[{_now_iso()}] Bắt đầu quét {len(targets)} profile ({prov.provider_id}) · "
                    f"Nền tảng: {', '.join(valid_platforms)} · {max_workers} luồng · "
                    f"headless={resolve_browser_headless(default=False)}"
                ],
                errors=[],
                started_at=_now_iso(),
                finished_at="",
            )
            initial_snapshot = self._scan.to_dict()

        self._emit("scan_updated", initial_snapshot)
        self._bg_executor.submit(
            self._run_scan_batch,
            prov,
            targets,
            tuple(valid_platforms),
            max_workers,
        )
        return initial_snapshot

    def _append_scan_log(self, message: str) -> None:
        line = f"[{_now_iso()}] {message}"
        with self._lock:
            self._scan.logs.append(line)
            if len(self._scan.logs) > 300:
                self._scan.logs = self._scan.logs[-300:]

    def _run_scan_batch(
        self,
        prov: BrowserProvider,
        targets: list[BrowserProfile],
        platforms: tuple[str, ...],
        max_workers: int,
    ) -> None:
        total = len(targets)

        def _scan_one(prof: BrowserProfile) -> tuple[BrowserProfile, list[SocialChannel], list[str], bool]:
            self._append_scan_log(f"Đang mở/kết nối session cho '{prof.name}'...")
            self._emit("scan_updated", self.get_scan_state())
            try:
                prof_channels, prof_errors = self._scan_profile_fn(prov, prof, platforms)
                return prof, prof_channels, prof_errors, True
            except Exception as exc:
                return prof, [], [f"{prof.name}: {exc}"], False

        try:
            with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="web-scan") as pool:
                fut_map = {pool.submit(_scan_one, prof): prof for prof in targets}
                for fut in as_completed(fut_map):
                    prof = fut_map[fut]
                    try:
                        _, prof_channels, prof_errors, _ok = fut.result()
                    except Exception as exc:
                        prof_channels, prof_errors = [], [f"{prof.name}: {exc}"]

                    if prof_channels:
                        for ch in prof_channels:
                            self._append_scan_log(
                                f"  + [{ch.platform_label}] {ch.display_name} ({ch.handle or ch.account_id}) · Profile: {prof.name}"
                            )
                        self._on_channels_discovered(prof_channels)

                    for err in prof_errors:
                        self._append_scan_log(f"  ! {err}")

                    with self._lock:
                        self._scan.completed_profiles += 1
                        self._scan.found_count += len(prof_channels)
                        self._scan.errors.extend(prof_errors)
                        cur = self._scan.completed_profiles
                        self._scan.progress_pct = (cur / total) * 100.0 if total else 100.0
                        self._scan.status_text = (
                            f"Đã xong {cur}/{total} profile · Tìm thấy {self._scan.found_count} kênh..."
                        )
                        snap = self._scan.to_dict()

                    self._emit("scan_updated", snap)
        finally:
            with self._lock:
                self._scan.scanning = False
                self._scan.progress_pct = 100.0
                self._scan.finished_at = _now_iso()
                err_cnt = len(self._scan.errors)
                summary = (
                    f"Hoàn tất quét {self._scan.completed_profiles}/{total} profile: "
                    f"tìm thấy {self._scan.found_count} kênh"
                    + (f" ({err_cnt} cảnh báo/lỗi)." if err_cnt else ".")
                )
                self._scan.status_text = summary
                self._scan.logs.append(f"[{_now_iso()}] {summary}")
                final_snap = self._scan.to_dict()

            self._emit("scan_updated", final_snap)
            try:
                prof_snap = self.list_profiles_snapshot(prov.provider_id)
                self._emit("profiles_updated", prof_snap)
            except Exception:
                pass
