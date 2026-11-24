"""Standalone synchronous TTS synthesis & voice catalog service with in-project audio storage."""
from __future__ import annotations

import hashlib
from pathlib import Path
import threading
from typing import Any
import uuid

from ..core.config import AppSettings, project_root
from ..core.ffmpeg_utils import ensure_ffmpeg_in_path
from ..tts.router import TTSRouter, wav_duration_sec


def _to_relative_posix(path: Path, base_dir: Path) -> str:
    try:
        return path.resolve().relative_to(base_dir.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _clamp_speed(raw_speed: float | None, default: float) -> float:
    val = default if raw_speed is None else float(raw_speed)
    return round(max(0.5, min(2.0, val)), 2)


class TTSService:
    """Thread-safe warm TTS service storing WAV artifacts in `<project_root>/storage/tts/`."""

    def __init__(
        self,
        settings: AppSettings,
        *,
        project_root_dir: Path | None = None,
        storage_dir: Path | None = None,
        router: TTSRouter | None = None,
    ) -> None:
        self.settings = settings
        self.project_root_dir = (project_root_dir or project_root()).resolve()
        self.storage_dir = (storage_dir or (self.project_root_dir / "storage" / "tts")).resolve()
        self._lock = threading.Lock()
        self._custom_router = router is not None
        self._router = router or self._build_router()

    def _build_router(self) -> TTSRouter:
        return TTSRouter(
            capcut_device_json=self.settings.capcut_device_json,
            vieneu_endpoint=self.settings.vieneu_endpoint,
            vieneu_clone_ref_audio=self.settings.vieneu_clone_ref_audio,
            vieneu_clone_ref_text=self.settings.vieneu_clone_ref_text,
        )

    def refresh_settings(self) -> None:
        """Rebuild the underlying router when runtime TTS settings change."""
        if self._custom_router:
            return
        with self._lock:
            self._router = self._build_router()

    def list_voices(self, *, provider: str | None = None) -> dict[str, Any]:
        """Return all available voices with descriptions, optionally filtered by provider."""
        voices = TTSRouter.available_voices()
        clean_provider = (provider or "").strip().lower()
        if clean_provider:
            voices = [v for v in voices if v.provider.lower() == clean_provider]

        with self._lock:
            endpoint = (self.settings.vieneu_endpoint or "").strip()
        vieneu_installed = TTSRouter.vieneu_installed()

        return {
            "total": len(voices),
            "voices": [
                {
                    "voice_id": v.full_id,
                    "provider": v.provider,
                    "raw_voice": v.raw_voice,
                    "display_name": v.display_name,
                    "badge": v.badge,
                    "description": v.description,
                }
                for v in voices
            ],
            "vieneu_installed": vieneu_installed,
            "vieneu_available": bool(vieneu_installed or endpoint),
        }

    def synthesize_sync(
        self,
        *,
        text: str,
        voice_id: str,
        speed: float | None = None,
    ) -> dict[str, Any]:
        """Synthesize `text` using `voice_id` into `storage/tts/` and return JSON with relative `file_path`."""
        ensure_ffmpeg_in_path()

        clean_text = (text or "").strip()
        if not clean_text:
            raise ValueError("Thiếu trường 'text' hoặc nội dung văn bản rỗng.")

        clean_voice = (voice_id or "").strip()
        if not clean_voice:
            raise ValueError("Thiếu trường 'voice_id'.")

        eff_speed = _clamp_speed(speed, self.settings.voice_speed)

        with self._lock:
            router = self._router
            key_parts = [clean_voice, f"{eff_speed:.2f}", clean_text]
            if clean_voice.startswith("vieneu:"):
                key_parts.append(self.settings.vieneu_endpoint)
            if clean_voice == "vieneu:__clone__":
                key_parts.extend(
                    [self.settings.vieneu_clone_ref_audio, self.settings.vieneu_clone_ref_text]
                )

        digest = hashlib.sha256("\n".join(key_parts).encode("utf-8")).hexdigest()[:16]
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        out_wav = self.storage_dir / f"tts_{digest}.wav"

        if out_wav.is_file() and out_wav.stat().st_size > 1024:
            duration_sec = round(wav_duration_sec(out_wav), 3)
            return {
                "file_path": _to_relative_posix(out_wav, self.project_root_dir),
                "voice_id": clean_voice,
                "speed": eff_speed,
                "duration_sec": duration_sec,
                "cached": True,
            }

        tmp_wav = self.storage_dir / f"tts_{digest}_{uuid.uuid4().hex[:6]}.tmp.wav"
        try:
            duration_sec = round(
                router.synthesize_single(clean_text, clean_voice, tmp_wav, speed=eff_speed),
                3,
            )
            tmp_wav.replace(out_wav)
        except Exception:
            tmp_wav.unlink(missing_ok=True)
            raise

        return {
            "file_path": _to_relative_posix(out_wav, self.project_root_dir),
            "voice_id": clean_voice,
            "speed": eff_speed,
            "duration_sec": duration_sec,
            "cached": False,
            "storage_dir": "/Users/tranhung/programing/mmo/social_media_poster/" + _to_relative_posix(out_wav, self.project_root_dir),
        }
