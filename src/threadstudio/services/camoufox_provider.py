"""Camoufox BrowserProvider using per-profile Actor Threads for sync Playwright safety."""
from __future__ import annotations

from concurrent.futures import Future
from dataclasses import dataclass
import json
import logging
from pathlib import Path
import queue
import shutil
import sys
import threading
import time
from typing import Any, Callable, TypeVar
from urllib.parse import quote, unquote, urlparse
import uuid

from playwright.sync_api import BrowserContext

from ..core.config import project_root
from .browser_provider import BrowserProfile, resolve_browser_headless

logger = logging.getLogger("threadstudio")
T = TypeVar("T")


def _import_human_persona():
    root_str = str(project_root())
    if root_str not in sys.path:
        sys.path.insert(0, root_str)
    from uploaders.human_actor import HumanPersona  # noqa: E402

    return HumanPersona


def _generate_camoufox_fingerprint(os_name: str) -> dict[str, Any]:
    """Generate a realistic, internally consistent Camoufox hardware fingerprint dict."""
    from camoufox.fingerprints import Screen, generate_fingerprint

    return generate_fingerprint(
        os=os_name,
        screen=Screen(min_width=1366, max_width=1920, min_height=768, max_height=1080),
    )


def normalize_proxy_string(proxy_str: str) -> str:
    """Normalize 'http://user:pass@host:port', 'host:port', or 'host:port:user:pass' into a URL."""
    raw = (proxy_str or "").strip()
    if not raw or raw.lower() == "direct":
        return ""

    if "@" not in raw:
        if "://" in raw:
            scheme, rest = raw.split("://", 1)
            scheme = scheme.strip().lower() or "http"
        else:
            scheme, rest = "http", raw
        parts = rest.split(":", 3)
        if len(parts) == 4 and parts[1].strip().isdigit():
            host, port_s, user, pw = parts[0].strip(), parts[1].strip(), parts[2].strip(), parts[3].strip()
            if host and user:
                raw = f"{scheme}://{quote(user, safe='')}:{quote(pw, safe='')}@{host}:{port_s}"
        elif "://" not in raw:
            raw = f"http://{raw}"
    elif "://" not in raw:
        raw = f"http://{raw}"

    try:
        parsed = urlparse(raw)
        port = parsed.port
    except ValueError as exc:
        raise ValueError(
            f"Proxy không hợp lệ: '{proxy_str}'. Định dạng đúng: http://user:pass@host:port hoặc host:port:user:pass"
        ) from exc

    if not parsed.hostname or not port:
        raise ValueError(
            f"Proxy không hợp lệ: '{proxy_str}'. Định dạng đúng: http://user:pass@host:port hoặc host:port:user:pass"
        )
    return raw


def mask_proxy_label(proxy_str: str) -> str:
    """Return a safe display label for a proxy URL with password masked."""
    raw = (proxy_str or "").strip()
    if not raw or raw.lower() == "direct":
        return "Direct"
    try:
        norm = normalize_proxy_string(raw)
        parsed = urlparse(norm)
        if parsed.hostname and parsed.port:
            if parsed.username and parsed.password:
                return f"{parsed.scheme}://{unquote(parsed.username)}:••••@{parsed.hostname}:{parsed.port}"
            if parsed.username:
                return f"{parsed.scheme}://{unquote(parsed.username)}@{parsed.hostname}:{parsed.port}"
            return f"{parsed.scheme}://{parsed.hostname}:{parsed.port}"
    except Exception:
        pass
    return raw


def parse_proxy_url(proxy_str: str) -> dict[str, str] | None:
    """Parse 'http://user:pass@host:port', 'host:port', or 'host:port:user:pass' into Playwright proxy dict."""
    norm = normalize_proxy_string(proxy_str)
    if not norm:
        return None
    parsed = urlparse(norm)
    cfg: dict[str, str] = {"server": f"{parsed.scheme}://{parsed.hostname}:{parsed.port}"}
    if parsed.username:
        cfg["username"] = unquote(parsed.username)
    if parsed.password:
        cfg["password"] = unquote(parsed.password)
    return cfg


@dataclass
class _ActorCommand:
    fn: Callable[[BrowserContext], Any] | None  # None signals shutdown
    future: Future


class _CamoufoxActor:
    """Dedicated owner thread for a single persistent Camoufox BrowserContext."""

    def __init__(
        self,
        profile_id: str,
        user_data_dir: Path,
        *,
        headless: bool = False,
        proxy_cfg: dict[str, str] | None = None,
        os_name: str = "macos",
        fingerprint: dict[str, Any] | None = None,
        persona: dict[str, Any] | None = None,
    ) -> None:
        self.profile_id = profile_id
        self.user_data_dir = user_data_dir
        self.headless = headless
        self.proxy_cfg = proxy_cfg
        self.os_name = os_name or "macos"
        self.fingerprint = fingerprint
        self.persona = persona or {}
        self._queue: queue.Queue[_ActorCommand] = queue.Queue()
        self._ready = Future()
        self._stopped = threading.Event()
        self._thread = threading.Thread(
            target=self._run_loop,
            name=f"camoufox-{profile_id[:8]}",
            daemon=True,
        )

    def start(self, timeout: float = 45.0) -> None:
        self._thread.start()
        self._ready.result(timeout=timeout)

    def is_alive(self) -> bool:
        return self._thread.is_alive() and not self._stopped.is_set()

    def submit(self, fn: Callable[[BrowserContext], T], timeout: float | None = None) -> T:
        if not self.is_alive():
            raise RuntimeError(f"Camoufox profile '{self.profile_id}' chưa chạy hoặc đã đóng.")
        fut: Future = Future()
        self._queue.put(_ActorCommand(fn=fn, future=fut))
        return fut.result(timeout=timeout)

    def stop(self, timeout: float = 15.0) -> None:
        if not self._thread.is_alive():
            self._stopped.set()
            return
        fut: Future = Future()
        self._queue.put(_ActorCommand(fn=None, future=fut))
        try:
            fut.result(timeout=timeout)
        finally:
            self._thread.join(timeout=3.0)

    def _run_loop(self) -> None:
        from camoufox.sync_api import Camoufox

        self.user_data_dir.mkdir(parents=True, exist_ok=True)
        mouse_speed = self.persona.get("mouse_speed_max")
        humanize_val: bool | float = float(mouse_speed) if isinstance(mouse_speed, (int, float)) and mouse_speed > 0 else True
        kwargs: dict[str, Any] = {
            "persistent_context": True,
            "user_data_dir": str(self.user_data_dir),
            "headless": self.headless,
            "humanize": humanize_val,
            "enable_cache": True,
            "os": self.os_name,
        }
        if self.fingerprint:
            kwargs["fingerprint"] = self.fingerprint
            kwargs["i_know_what_im_doing"] = True
        if self.proxy_cfg:
            kwargs["proxy"] = self.proxy_cfg
            kwargs["geoip"] = True

        cm = None
        try:
            cm = Camoufox(**kwargs)
            context: BrowserContext = cm.__enter__()
            if not context.pages:
                context.new_page()
            self._ready.set_result(True)
        except Exception as exc:
            self._stopped.set()
            if not self._ready.done():
                self._ready.set_exception(exc)
            return

        try:
            while True:
                cmd = self._queue.get()
                if cmd.fn is None:
                    cmd.future.set_result(True)
                    break
                try:
                    res = cmd.fn(context)
                    cmd.future.set_result(res)
                except Exception as exc:
                    cmd.future.set_exception(exc)
        finally:
            self._stopped.set()
            if cm is not None:
                try:
                    cm.__exit__(None, None, None)
                except Exception:
                    pass


class CamoufoxProvider:
    """Manages local Camoufox profiles and their live Actor Thread sessions."""

    provider_id = "camoufox"
    display_name = "Camoufox (Playwright Native)"
    supports_profile_crud = True

    def __init__(self, profiles_root: Path | None = None) -> None:
        self.profiles_root = profiles_root or (project_root() / "user_data" / "camoufox_profiles")
        self.profiles_root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._actors: dict[str, _CamoufoxActor] = {}

    def _meta_path(self, profile_id: str) -> Path:
        return self.profiles_root / profile_id / "profile.json"

    def _fingerprint_path(self, profile_id: str) -> Path:
        return self.profiles_root / profile_id / "fingerprint.json"

    def _persona_path(self, profile_id: str) -> Path:
        return self.profiles_root / profile_id / "persona.json"

    def _browser_data_dir(self, profile_id: str) -> Path:
        return self.profiles_root / profile_id / "browser_data"

    def ensure_fingerprint(
        self,
        profile_id: str,
        os_name: str = "macos",
        *,
        force_regenerate: bool = False,
    ) -> dict[str, Any]:
        """Load the locked fingerprint for a profile, or generate & persist one if missing."""
        fp_path = self._fingerprint_path(profile_id)
        if not force_regenerate and fp_path.exists():
            try:
                data = json.loads(fp_path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data:
                    return data
            except Exception as exc:
                logger.warning("Fingerprint bị lỗi cho profile %s (%s), đang tạo lại.", profile_id, exc)

        norm_os = os_name if os_name in ("macos", "windows", "linux") else "macos"
        fp = _generate_camoufox_fingerprint(norm_os)
        fp_path.parent.mkdir(parents=True, exist_ok=True)
        fp_path.write_text(json.dumps(fp, ensure_ascii=False, indent=2), encoding="utf-8")
        return fp

    def get_persona(self, profile_id: str) -> dict[str, Any]:
        """Load the persisted behavioral persona for a profile, creating one if missing."""
        HumanPersona = _import_human_persona()
        persona = HumanPersona.load_or_create(self._persona_path(profile_id), seed=profile_id)
        return persona.to_dict()

    def regenerate_fingerprint(self, profile_id: str) -> dict[str, Any]:
        """Explicitly regenerate fingerprint for a stopped profile."""
        with self._lock:
            self._prune_dead_actors()
            if profile_id in self._actors:
                raise RuntimeError("Hãy Kill profile trước khi tạo lại fingerprint.")
            meta = self._read_meta(profile_id)
            if not meta:
                raise KeyError(f"Không tìm thấy Camoufox profile: {profile_id}")
            os_name = str(meta.get("os") or "macos")
            return self.ensure_fingerprint(profile_id, os_name, force_regenerate=True)

    def _read_meta(self, profile_id: str) -> dict[str, Any]:
        meta_file = self._meta_path(profile_id)
        if not meta_file.exists():
            return {}
        return json.loads(meta_file.read_text(encoding="utf-8"))

    def _write_meta(self, profile_id: str, data: dict[str, Any]) -> None:
        meta_file = self._meta_path(profile_id)
        meta_file.parent.mkdir(parents=True, exist_ok=True)
        meta_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _prune_dead_actors(self) -> None:
        dead = [pid for pid, act in self._actors.items() if not act.is_alive()]
        for pid in dead:
            del self._actors[pid]

    def list_profiles(self) -> list[BrowserProfile]:
        with self._lock:
            self._prune_dead_actors()
            running_ids = set(self._actors.keys())

        profiles: list[BrowserProfile] = []
        for entry in sorted(self.profiles_root.iterdir()):
            if not entry.is_dir():
                continue
            meta_file = entry / "profile.json"
            if not meta_file.exists():
                continue
            try:
                raw = json.loads(meta_file.read_text(encoding="utf-8"))
            except Exception:
                continue
            pid = str(raw.get("id") or entry.name)
            proxy_str = (raw.get("proxy") or "").strip()
            profiles.append(
                BrowserProfile(
                    id=pid,
                    name=str(raw.get("name") or pid),
                    provider_id=self.provider_id,
                    is_running=pid in running_ids,
                    proxy_label=mask_proxy_label(proxy_str),
                    last_launch=raw.get("last_launch"),
                    os_name=str(raw.get("os") or "macos"),
                    raw=raw,
                )
            )
        profiles.sort(key=lambda p: p.name.lower())
        return profiles

    def create_profile(
        self,
        name: str,
        *,
        proxy: str = "",
        os_name: str = "macos",
    ) -> BrowserProfile:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Tên profile không được để trống.")
        norm_proxy = normalize_proxy_string(proxy) if proxy.strip() else ""
        norm_os = os_name if os_name in ("macos", "windows", "linux") else "macos"

        pid = str(uuid.uuid4())
        meta = {
            "id": pid,
            "name": clean_name,
            "proxy": norm_proxy,
            "os": norm_os,
            "created_at": int(time.time()),
            "last_launch": None,
        }
        self._write_meta(pid, meta)
        self._browser_data_dir(pid).mkdir(parents=True, exist_ok=True)
        try:
            self.ensure_fingerprint(pid, norm_os)
        except Exception as exc:
            logger.warning("Không thể sinh fingerprint cho profile %s: %s", pid, exc)
        try:
            self.get_persona(pid)
        except Exception as exc:
            logger.warning("Không thể sinh persona cho profile %s: %s", pid, exc)
        return BrowserProfile(
            id=pid,
            name=clean_name,
            provider_id=self.provider_id,
            is_running=False,
            proxy_label=mask_proxy_label(norm_proxy),
            last_launch=None,
            os_name=norm_os,
            raw=meta,
        )

    def update_profile(
        self,
        profile_id: str,
        *,
        name: str | None = None,
        proxy: str | None = None,
        os_name: str | None = None,
    ) -> BrowserProfile:
        with self._lock:
            self._prune_dead_actors()
            if profile_id in self._actors:
                raise RuntimeError("Hãy Kill profile trước khi chỉnh sửa.")

            meta = self._read_meta(profile_id)
            if not meta:
                raise KeyError(f"Không tìm thấy Camoufox profile: {profile_id}")

            if name is not None:
                clean_name = name.strip()
                if not clean_name:
                    raise ValueError("Tên profile không được để trống.")
                meta["name"] = clean_name

            if proxy is not None:
                meta["proxy"] = normalize_proxy_string(proxy) if proxy.strip() else ""

            old_os = str(meta.get("os") or "macos")
            if os_name is not None:
                meta["os"] = os_name if os_name in ("macos", "windows", "linux") else "macos"

            self._write_meta(profile_id, meta)
            if os_name is not None and meta["os"] != old_os:
                logger.info(
                    "Profile %s đổi OS (%s -> %s), đang tạo lại fingerprint khớp OS mới.",
                    profile_id,
                    old_os,
                    meta["os"],
                )
                try:
                    self.ensure_fingerprint(profile_id, meta["os"], force_regenerate=True)
                except Exception as exc:
                    logger.warning("Không thể tạo lại fingerprint sau khi đổi OS: %s", exc)

        proxy_str = str(meta.get("proxy") or "").strip()
        return BrowserProfile(
            id=str(meta.get("id") or profile_id),
            name=str(meta.get("name") or profile_id),
            provider_id=self.provider_id,
            is_running=False,
            proxy_label=mask_proxy_label(proxy_str),
            last_launch=meta.get("last_launch"),
            os_name=str(meta.get("os") or "macos"),
            raw=meta,
        )

    def delete_profile(self, profile_id: str) -> None:
        with self._lock:
            self._prune_dead_actors()
            if profile_id in self._actors:
                raise RuntimeError("Hãy Kill profile trước khi xóa.")
        target = self.profiles_root / profile_id
        if target.exists():
            shutil.rmtree(target)

    def is_running_headless(self, profile_id: str) -> bool | None:
        """Return True/False if the profile actor is alive, or None if not running."""
        with self._lock:
            self._prune_dead_actors()
            actor = self._actors.get(profile_id)
            if actor is not None and actor.is_alive():
                return bool(actor.headless)
            return None

    def _get_or_start_actor(
        self,
        profile_id: str,
        *,
        headless: bool = False,
        force_headed: bool = False,
    ) -> _CamoufoxActor:
        actor_to_stop: _CamoufoxActor | None = None
        with self._lock:
            self._prune_dead_actors()
            actor = self._actors.get(profile_id)
            if actor is not None and actor.is_alive():
                if force_headed and actor.headless:
                    actor_to_stop = self._actors.pop(profile_id, None)
                else:
                    return actor

        if actor_to_stop is not None:
            actor_to_stop.stop()

        with self._lock:
            self._prune_dead_actors()
            actor = self._actors.get(profile_id)
            if actor is not None and actor.is_alive():
                if not (force_headed and actor.headless):
                    return actor

            meta = self._read_meta(profile_id)
            if not meta:
                raise KeyError(f"Không tìm thấy Camoufox profile: {profile_id}")

            proxy_cfg = parse_proxy_url(meta.get("proxy", ""))
            os_name = str(meta.get("os") or "macos")
            fingerprint_data: dict[str, Any] | None = None
            persona_data: dict[str, Any] | None = None
            try:
                fingerprint_data = self.ensure_fingerprint(profile_id, os_name)
            except Exception as exc:
                logger.warning("Không thể nạp fingerprint cho profile %s: %s", profile_id, exc)
            try:
                persona_data = self.get_persona(profile_id)
            except Exception as exc:
                logger.warning("Không thể nạp persona cho profile %s: %s", profile_id, exc)

            actor = _CamoufoxActor(
                profile_id=profile_id,
                user_data_dir=self._browser_data_dir(profile_id),
                headless=headless,
                proxy_cfg=proxy_cfg,
                os_name=os_name,
                fingerprint=fingerprint_data,
                persona=persona_data,
            )
            actor.start()
            self._actors[profile_id] = actor

            meta["last_launch"] = int(time.time())
            self._write_meta(profile_id, meta)
            return actor

    def start_profile(self, profile_id: str, *, headless: bool | None = None) -> None:
        force_headed = headless is False
        resolved = resolve_browser_headless(default=False) if headless is None else headless
        self._get_or_start_actor(profile_id, headless=resolved, force_headed=force_headed)

    def kill_profile(self, profile_id: str) -> None:
        with self._lock:
            actor = self._actors.pop(profile_id, None)
        if actor is not None:
            actor.stop()

    def kill_all(self) -> None:
        with self._lock:
            actors = list(self._actors.values())
            self._actors.clear()
        for actor in actors:
            actor.stop()

    def run_in_session(
        self,
        profile_id: str,
        task: Callable[[BrowserContext], T],
        *,
        auto_start: bool = True,
        headless: bool | None = None,
    ) -> T:
        force_headed = headless is False
        with self._lock:
            self._prune_dead_actors()
            actor = self._actors.get(profile_id)

        needs_restart = actor is not None and actor.is_alive() and force_headed and actor.headless
        if actor is None or not actor.is_alive() or needs_restart:
            if not auto_start and not needs_restart:
                raise RuntimeError(f"Camoufox profile '{profile_id}' chưa được bật.")
            resolved = resolve_browser_headless(default=False) if headless is None else headless
            actor = self._get_or_start_actor(profile_id, headless=resolved, force_headed=force_headed)

        return actor.submit(task)
