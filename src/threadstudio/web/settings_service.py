"""Thread-safe Studio Settings, Voice Catalog, Audition & Media Folder Service."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import threading
from typing import Any, Callable
import uuid

from ..ai.gemini_client import (
    DEFAULT_GEMINI_MODEL,
    FALLBACK_GEMINI_MODELS,
    generate_gemini_json,
    resolve_gemini_credentials,
)
from ..core.config import AppSettings, project_root
from ..core.ffmpeg_utils import ensure_ffmpeg_in_path
from ..core.models import VoiceAssignMode
from ..render.ffmpeg_compositor import (
    AUDIO_EXTS,
    VIDEO_EXTS,
    detect_hardware_encoder,
    list_media_files,
    nvenc_available,
)
from ..tts.router import TTSRouter
from .account_manager import mask_secret

_ALLOWED_AUDIO_SAMPLE_EXTS = {".wav", ".mp3", ".flac", ".m4a", ".ogg"}
_MAX_CLONE_SAMPLE_BYTES = 25 * 1024 * 1024
_MAX_PREVIEW_CACHE_FILES = 120


def _clamp_int(val: Any, default: int, lo: int, hi: int) -> int:
    try:
        num = int(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, num))


def _clamp_float(val: Any, default: float, lo: float, hi: float) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, num))


def _safe_sample_filename(raw_name: str) -> str:
    stem = Path(raw_name or "sample.wav").stem
    ext = Path(raw_name or "sample.wav").suffix.lower()
    if ext not in _ALLOWED_AUDIO_SAMPLE_EXTS:
        raise ValueError(
            f"Định dạng file mẫu '{ext or '(trống)'}' không được hỗ trợ. Chỉ nhận: .wav, .mp3, .flac, .m4a, .ogg."
        )
    clean_stem = re.sub(r"[^a-zA-Z0-9._-]+", "_", stem).strip("._-") or "voice_sample"
    return f"{clean_stem[:48]}_{uuid.uuid4().hex[:6]}{ext}"


def _folder_stats(folder: str, exts: set[str]) -> dict[str, Any]:
    cleaned = (folder or "").strip()
    if not cleaned:
        return {"path": "", "exists": False, "count": 0}
    p = Path(cleaned)
    if not p.is_dir():
        return {"path": cleaned, "exists": False, "count": 0}
    files = list_media_files(cleaned, exts)
    return {"path": cleaned, "exists": True, "count": len(files)}


class SettingsService:
    """Single source of truth for runtime Web Studio settings with atomic disk persistence."""

    def __init__(
        self,
        settings: AppSettings,
        *,
        settings_path: Path | None = None,
        on_updated: Callable[[AppSettings], None] | None = None,
    ) -> None:
        self.settings = settings
        self.settings_path = settings_path or (project_root() / "user_data" / "settings.json")
        self._runtime_dir = (
            settings_path.parent if settings_path is not None else self.settings.user_data_dir()
        )
        self._on_updated = on_updated
        self._lock = threading.Lock()

    def _save_atomic_locked(self) -> None:
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.settings_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.settings.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.settings_path)

    def get_public_payload(self) -> dict[str, Any]:
        with self._lock:
            cfg = self.settings
            cfg_key = (cfg.gemini_api_key or "").strip()
            env_key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
            effective_key, effective_model = resolve_gemini_credentials(cfg)

            if cfg_key:
                key_source = "settings"
                masked_key = mask_secret(cfg_key)
            elif env_key:
                key_source = "env"
                masked_key = mask_secret(env_key)
            else:
                key_source = "none"
                masked_key = ""

            vieneu_installed = TTSRouter.vieneu_installed()
            vieneu_available = bool(vieneu_installed or (cfg.vieneu_endpoint or "").strip())
            hw_info = detect_hardware_encoder()

            return {
                "ai": {
                    "has_gemini_api_key": bool(effective_key),
                    "gemini_api_key_masked": masked_key,
                    "key_source": key_source,
                    "gemini_model": cfg.gemini_model or effective_model or DEFAULT_GEMINI_MODEL,
                    "available_models": list(FALLBACK_GEMINI_MODELS),
                },
                "voice": {
                    "selected_voices": list(cfg.selected_voices),
                    "voice_assign_mode": (
                        cfg.voice_assign_mode
                        if cfg.voice_assign_mode in (VoiceAssignMode.RANDOM.value, VoiceAssignMode.SINGLE.value)
                        else VoiceAssignMode.RANDOM.value
                    ),
                    "voice_speed": round(float(cfg.voice_speed), 2),
                    "preview_voice_id": cfg.preview_voice_id,
                    "vieneu_installed": vieneu_installed,
                    "vieneu_available": vieneu_available,
                    "vieneu_endpoint": cfg.vieneu_endpoint,
                    "vieneu_clone_ref_audio": cfg.vieneu_clone_ref_audio,
                    "vieneu_clone_ref_text": cfg.vieneu_clone_ref_text,
                    "capcut_device_json": cfg.capcut_device_json,
                },
                "media": {
                    "bg_video_dir": cfg.media.bg_video_dir,
                    "sub_video_dir": cfg.media.sub_video_dir,
                    "bgm_dir": cfg.media.bgm_dir,
                    "sfx_dir": cfg.media.sfx_dir,
                    "bgm_enabled": bool(cfg.media.bgm_enabled),
                    "bgm_volume_pct": int(cfg.media.bgm_volume_pct),
                    "sfx_enabled": bool(cfg.media.sfx_enabled),
                    "sfx_volume_pct": int(cfg.media.sfx_volume_pct),
                    "stats": {
                        "bg_video": _folder_stats(cfg.media.bg_video_dir, VIDEO_EXTS),
                        "sub_video": _folder_stats(cfg.media.sub_video_dir, VIDEO_EXTS),
                        "bgm": _folder_stats(cfg.media.bgm_dir, AUDIO_EXTS),
                        "sfx": _folder_stats(cfg.media.sfx_dir, AUDIO_EXTS),
                    },
                },
                "performance": {
                    "max_scrape_workers": int(cfg.max_scrape_workers),
                    "max_ai_workers": int(cfg.max_ai_workers),
                    "max_tts_workers": int(cfg.max_tts_workers),
                    "max_render_workers": int(cfg.max_render_workers),
                    "prefer_nvenc": bool(cfg.prefer_nvenc),
                    "nvenc_available": bool(nvenc_available()),
                    "hw_platform": hw_info["platform"],
                    "hw_encoder_codec": hw_info["codec"],
                    "hw_encoder_available": bool(hw_info["available"]),
                    "hw_encoder_label": hw_info["label"],
                    "output_root": cfg.output_root,
                    "resolved_output_root": str(cfg.resolved_output_root()),
                },
                "publishing": {
                    "default_hashtags": list(cfg.default_hashtags),
                },
            }

    def update_settings(self, body: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(body, dict):
            raise ValueError("Payload cài đặt phải là JSON object.")

        ai_in = body.get("ai") if isinstance(body.get("ai"), dict) else {}
        voice_in = body.get("voice") if isinstance(body.get("voice"), dict) else {}
        media_in = body.get("media") if isinstance(body.get("media"), dict) else {}
        perf_in = body.get("performance") if isinstance(body.get("performance"), dict) else {}
        pub_in = body.get("publishing") if isinstance(body.get("publishing"), dict) else {}

        with self._lock:
            cfg = self.settings

            # --- AI ---
            if bool(ai_in.get("clear_gemini_api_key")) or bool(body.get("clear_gemini_api_key")):
                cfg.gemini_api_key = ""
            else:
                new_key = ai_in.get("gemini_api_key", body.get("gemini_api_key"))
                if isinstance(new_key, str) and new_key.strip():
                    cfg.gemini_api_key = new_key.strip()

            new_model = ai_in.get("gemini_model", body.get("gemini_model"))
            if isinstance(new_model, str) and new_model.strip():
                cfg.gemini_model = new_model.strip()

            # --- Voice ---
            for attr in ("vieneu_endpoint", "vieneu_clone_ref_audio", "vieneu_clone_ref_text", "capcut_device_json"):
                if attr in voice_in and isinstance(voice_in[attr], str):
                    setattr(cfg, attr, voice_in[attr].strip())

            vieneu_available = bool(TTSRouter.vieneu_installed() or (cfg.vieneu_endpoint or "").strip())

            raw_voices = voice_in.get("selected_voices", body.get("selected_voices"))
            if raw_voices is not None:
                if not isinstance(raw_voices, list):
                    raise ValueError("Danh sách giọng đọc phải là mảng.")
                cleaned_voices = [str(v).strip() for v in raw_voices if str(v).strip()]
                if not vieneu_available:
                    cleaned_voices = [v for v in cleaned_voices if not v.startswith("vieneu:")]
                if not cleaned_voices:
                    raise ValueError(
                        "Vui lòng chọn ít nhất 1 giọng đọc AI khả dụng (VieNeu hiện chưa cài hoặc chưa cấu hình HTTP Server)."
                        if not vieneu_available
                        else "Vui lòng chọn ít nhất 1 giọng đọc AI."
                    )
                cfg.selected_voices = list(dict.fromkeys(cleaned_voices))

            raw_mode = voice_in.get("voice_assign_mode", body.get("voice_assign_mode"))
            if raw_mode is not None:
                mode_str = str(raw_mode).strip()
                valid_modes = {VoiceAssignMode.RANDOM.value, VoiceAssignMode.SINGLE.value}
                if mode_str not in valid_modes:
                    raise ValueError("Chế độ phối giọng chỉ hỗ trợ 'random' hoặc 'single'.")
                cfg.voice_assign_mode = mode_str

            raw_speed = voice_in.get("voice_speed", body.get("voice_speed"))
            if raw_speed is not None:
                cfg.voice_speed = round(_clamp_float(raw_speed, cfg.voice_speed, 0.7, 1.8), 2)

            if "preview_voice_id" in voice_in and isinstance(voice_in["preview_voice_id"], str):
                if voice_in["preview_voice_id"].strip():
                    cfg.preview_voice_id = voice_in["preview_voice_id"].strip()

            # --- Media ---
            for attr in ("bg_video_dir", "sub_video_dir", "bgm_dir", "sfx_dir"):
                if attr in media_in and isinstance(media_in[attr], str):
                    setattr(cfg.media, attr, media_in[attr].strip())

            if "bgm_volume_pct" in media_in:
                cfg.media.bgm_volume_pct = _clamp_int(media_in["bgm_volume_pct"], cfg.media.bgm_volume_pct, 0, 100)
            if "bgm_enabled" in media_in:
                cfg.media.bgm_enabled = bool(media_in["bgm_enabled"]) and cfg.media.bgm_volume_pct > 0
            elif "bgm_volume_pct" in media_in:
                cfg.media.bgm_enabled = cfg.media.bgm_volume_pct > 0

            if "sfx_volume_pct" in media_in:
                cfg.media.sfx_volume_pct = _clamp_int(media_in["sfx_volume_pct"], cfg.media.sfx_volume_pct, 0, 100)
            if "sfx_enabled" in media_in:
                cfg.media.sfx_enabled = bool(media_in["sfx_enabled"]) and cfg.media.sfx_volume_pct > 0
            elif "sfx_volume_pct" in media_in:
                cfg.media.sfx_enabled = cfg.media.sfx_volume_pct > 0

            # --- Performance ---
            if "max_scrape_workers" in perf_in:
                cfg.max_scrape_workers = _clamp_int(perf_in["max_scrape_workers"], cfg.max_scrape_workers, 1, 6)
            if "max_ai_workers" in perf_in:
                cfg.max_ai_workers = _clamp_int(perf_in["max_ai_workers"], cfg.max_ai_workers, 1, 12)
            if "max_tts_workers" in perf_in:
                cfg.max_tts_workers = _clamp_int(perf_in["max_tts_workers"], cfg.max_tts_workers, 1, 12)
            if "max_render_workers" in perf_in:
                cfg.max_render_workers = _clamp_int(perf_in["max_render_workers"], cfg.max_render_workers, 1, 6)
            if "prefer_nvenc" in perf_in:
                cfg.prefer_nvenc = bool(perf_in["prefer_nvenc"])
            if "output_root" in perf_in and isinstance(perf_in["output_root"], str):
                cfg.output_root = perf_in["output_root"].strip()

            # --- Publishing defaults ---
            raw_default_hashtags = pub_in.get("default_hashtags", body.get("default_hashtags"))
            if raw_default_hashtags is not None:
                if not isinstance(raw_default_hashtags, list):
                    raise ValueError("Danh sách hashtag mặc định phải là mảng.")
                cleaned_tags: list[str] = []
                seen_lower: set[str] = set()
                for item in raw_default_hashtags:
                    token = str(item or "").strip().lstrip("#").strip()
                    if not token:
                        continue
                    key = token.lower()
                    if key in seen_lower:
                        continue
                    seen_lower.add(key)
                    cleaned_tags.append(token)
                cfg.default_hashtags = cleaned_tags

            self._save_atomic_locked()

        if self._on_updated is not None:
            self._on_updated(self.settings)

        return self.get_public_payload()

    def save_clone_sample(self, filename: str, payload_bytes: bytes) -> dict[str, Any]:
        if not payload_bytes:
            raise ValueError("File âm thanh mẫu rỗng (0 bytes).")
        if len(payload_bytes) > _MAX_CLONE_SAMPLE_BYTES:
            raise ValueError("File âm thanh mẫu vượt quá giới hạn 25 MB.")
        safe_name = _safe_sample_filename(filename)

        samples_dir = self._runtime_dir / "voice_samples"
        samples_dir.mkdir(parents=True, exist_ok=True)
        dest = (samples_dir / safe_name).resolve()
        if not dest.is_relative_to(samples_dir.resolve()):
            raise ValueError("Đường dẫn file mẫu không hợp lệ.")
        dest.write_bytes(payload_bytes)

        with self._lock:
            self.settings.vieneu_clone_ref_audio = str(dest)
            self._save_atomic_locked()

        return {
            "path": str(dest),
            "filename": safe_name,
            "size_bytes": len(payload_bytes),
        }

    def list_voices_payload(self) -> dict[str, Any]:
        voices = TTSRouter.available_voices()
        with self._lock:
            endpoint = (self.settings.vieneu_endpoint or "").strip()
        vieneu_installed = TTSRouter.vieneu_installed()
        return {
            "voices": [
                {
                    "full_id": v.full_id,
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

    def synthesize_voice_preview(
        self,
        *,
        text: str,
        voice_id: str,
        speed: float | None = None,
    ) -> tuple[Path, bool]:
        """Return `(wav_path, cache_hit)` reusing cached preview WAVs when text/voice/speed match."""
        ensure_ffmpeg_in_path()
        clean_text = (text or "").strip()[:280]
        if not clean_text:
            raise ValueError("Vui lòng nhập nội dung câu để nghe thử.")
        clean_voice = (voice_id or "").strip() or self.settings.preview_voice_id
        eff_speed = round(_clamp_float(speed, self.settings.voice_speed, 0.7, 1.8), 2)

        with self._lock:
            router = TTSRouter(
                capcut_device_json=self.settings.capcut_device_json,
                vieneu_endpoint=self.settings.vieneu_endpoint,
                vieneu_clone_ref_audio=self.settings.vieneu_clone_ref_audio,
                vieneu_clone_ref_text=self.settings.vieneu_clone_ref_text,
            )
            key_parts = [clean_voice, f"{eff_speed:.2f}", clean_text]
            if clean_voice.startswith("vieneu:"):
                key_parts.append(self.settings.vieneu_endpoint)
            if clean_voice == "vieneu:__clone__":
                key_parts.extend([self.settings.vieneu_clone_ref_audio, self.settings.vieneu_clone_ref_text])

        digest = hashlib.sha256("\n".join(key_parts).encode("utf-8")).hexdigest()[:20]
        previews_dir = self._runtime_dir / "voice_previews"
        previews_dir.mkdir(parents=True, exist_ok=True)
        out_wav = previews_dir / f"pv_{digest}.wav"

        if out_wav.is_file() and out_wav.stat().st_size > 1024:
            return out_wav, True

        tmp_wav = previews_dir / f"pv_{digest}_{uuid.uuid4().hex[:6]}.tmp.wav"
        try:
            router.synthesize_single(clean_text, clean_voice, tmp_wav, speed=eff_speed)
            tmp_wav.replace(out_wav)
        except Exception:
            tmp_wav.unlink(missing_ok=True)
            raise

        # Keep preview cache bounded
        try:
            cached_files = sorted(
                previews_dir.glob("pv_*.wav"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            for stale in cached_files[_MAX_PREVIEW_CACHE_FILES:]:
                stale.unlink(missing_ok=True)
        except Exception:
            pass

        return out_wav, False

    def test_gemini_connection(
        self,
        *,
        api_key: str = "",
        model: str = "",
    ) -> dict[str, Any]:
        _, resolved_model = resolve_gemini_credentials(
            self.settings,
            api_key=api_key,
            model=model,
        )
        res = generate_gemini_json(
            [{"text": 'Chỉ trả về JSON hợp lệ theo mẫu: {"ok": true}'}],
            settings=self.settings,
            api_key=api_key,
            model=model,
            temperature=0.0,
            timeout=12.0,
            max_retries=0,
        )
        return {
            "ok": True,
            "model": resolved_model,
            "response": res,
            "message": f"Kết nối Gemini ({resolved_model}) thành công!",
        }
