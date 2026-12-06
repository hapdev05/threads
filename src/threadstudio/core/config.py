"""Persistent configuration, API keys, concurrency limits, and presets."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

from .models import CommentMode, LayoutConfig, MediaConfig, PresetProfile, VoiceAssignMode
from .settings_validation import normalize

logger = logging.getLogger(__name__)


def project_root() -> Path:
    return Path(__file__).resolve().parents[3]


@dataclass
class AppSettings:
    theme: str = "dark"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    vieneu_endpoint: str = ""  # Optional local VieNeu HTTP server or empty for local SDK
    vieneu_clone_ref_audio: str = ""
    vieneu_clone_ref_text: str = ""
    capcut_device_json: str = ""

    # Concurrency limits for Stage-Pipelined Batch Orchestrator
    max_scrape_workers: int = 2
    max_ai_workers: int = 4
    max_tts_workers: int = 4
    max_render_workers: int = 2
    prefer_nvenc: bool = True

    # Active workspace defaults
    require_review_default: bool = True
    comment_mode: str = CommentMode.TOP_LIKES_WITH_AUTHOR.value
    max_comments: int = 6
    voice_speed: float = 1.20
    preview_voice_id: str = "capcut:BV421_vivn_streaming"
    voice_assign_mode: str = VoiceAssignMode.RANDOM.value
    selected_voices: list[str] = field(
        default_factory=lambda: [
            "capcut:BV421_vivn_streaming",
            "capcut:BV075_streaming",
            "capcut:BV074_streaming",
            "edge:vi-VN-NamMinhNeural",
        ]
    )
    layout: LayoutConfig = field(default_factory=LayoutConfig)
    media: MediaConfig = field(default_factory=MediaConfig)
    presets: list[PresetProfile] = field(default_factory=list)
    output_root: str = ""

    def resolved_output_root(self) -> Path:
        p = Path(self.output_root) if self.output_root else (project_root() / "output")
        p.mkdir(parents=True, exist_ok=True)
        return p

    def user_data_dir(self) -> Path:
        p = project_root() / "user_data"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def to_dict(self) -> dict[str, Any]:
        return {
            "theme": self.theme,
            "gemini_api_key": self.gemini_api_key,
            "gemini_model": self.gemini_model,
            "vieneu_endpoint": self.vieneu_endpoint,
            "vieneu_clone_ref_audio": self.vieneu_clone_ref_audio,
            "vieneu_clone_ref_text": self.vieneu_clone_ref_text,
            "capcut_device_json": self.capcut_device_json,
            "max_scrape_workers": self.max_scrape_workers,
            "max_ai_workers": self.max_ai_workers,
            "max_tts_workers": self.max_tts_workers,
            "max_render_workers": self.max_render_workers,
            "prefer_nvenc": self.prefer_nvenc,
            "require_review_default": self.require_review_default,
            "comment_mode": self.comment_mode,
            "max_comments": self.max_comments,
            "voice_speed": self.voice_speed,
            "preview_voice_id": self.preview_voice_id,
            "voice_assign_mode": self.voice_assign_mode,
            "selected_voices": list(self.selected_voices),
            "layout": self.layout.to_dict(),
            "media": self.media.to_dict(),
            "presets": [p.to_dict() for p in self.presets],
            "output_root": self.output_root,
        }

    @classmethod
    def defaults(cls) -> AppSettings:
        sample_root = project_root() / "assets" / "sample_media"
        return cls(
            media=MediaConfig(
                bg_video_dir=str(sample_root / "bg_grid"),
                sub_video_dir=str(sample_root / "sub_videos"),
                bgm_dir=str(sample_root / "bgm"),
                sfx_dir=str(sample_root / "sfx"),
            ),
            presets=_default_presets(sample_root),
        )

    @classmethod
    def from_dict(cls, raw: Any, *, strict: bool = False) -> AppSettings:
        defaults = cls.defaults()
        errors: list[str] = []
        data = normalize(raw, defaults.to_dict(), errors)
        if errors:
            message = "Invalid settings fields: " + ", ".join(errors)
            if strict:
                raise ValueError(message)
            logger.warning("%s. Using defaults for those fields.", message)
        for name in ("bg_video_dir", "sub_video_dir", "bgm_dir", "sfx_dir"):
            if not data["media"][name]:
                data["media"][name] = getattr(defaults.media, name)
        data["layout"] = LayoutConfig.from_dict(data["layout"])
        data["media"] = MediaConfig.from_dict(data["media"])
        data["presets"] = [PresetProfile.from_dict(p) for p in data["presets"]]
        return cls(**data)

    @classmethod
    def load(cls, path: Path | None = None) -> AppSettings:
        cfg_path = path or (project_root() / "user_data" / "settings.json")
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            inst = cls.defaults()
            try:
                inst.save(cfg_path)
            except OSError as exc:
                logger.warning("Failed to initialize settings at %s (%s)", cfg_path, type(exc).__name__)
            return inst
        except (OSError, ValueError, RecursionError) as exc:
            logger.warning("Failed to load settings from %s (%s). Using defaults.", cfg_path, type(exc).__name__)
            return cls.defaults()
        return cls.from_dict(raw)

    def save(self, path: Path | None = None) -> None:
        cfg_path = path or (project_root() / "user_data" / "settings.json")
        write_settings(cfg_path, self.to_dict())


def write_settings(path: Path, data: dict[str, Any]) -> None:
    """Replace a JSON file only after serialization and flush succeed."""
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=".settings-", delete=False
    )
    try:
        with temp:
            temp.write(text)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def _default_presets(sample_root: Path) -> list[PresetProfile]:
    return [
        PresetProfile(
            name="Bình Luận Cộng Đồng (Giống Video Mẫu 1)",
            comment_mode=CommentMode.TOP_LIKES_WITH_AUTHOR.value,
            max_comments=6,
            voice_speed=1.20,
            voice_assign_mode=VoiceAssignMode.RANDOM.value,
            selected_voices=[
                "capcut:BV421_vivn_streaming",
                "capcut:BV075_streaming",
                "capcut:BV074_streaming",
                "edge:vi-VN-NamMinhNeural",
            ],
            media=MediaConfig(
                bg_video_dir=str(sample_root / "bg_grid"),
                sub_video_dir=str(sample_root / "sub_videos"),
                bgm_dir=str(sample_root / "bgm"),
                sfx_dir=str(sample_root / "sfx"),
                bgm_enabled=True,
                bgm_volume_pct=20,
                sfx_enabled=False,
                sfx_volume_pct=40,
            ),
            layout=LayoutConfig(
                card_x_pct=50.0,
                card_y_pct=28.0,
                card_scale_pct=108.0,
                card_radius_px=0,
                card_theme="light",
                sub_enabled=True,
                sub_x_pct=50.0,
                sub_y_pct=64.0,
                sub_w_pct=86.0,
                sub_h_pct=26.0,
            ),
        ),
        PresetProfile(
            name="Kể Chuyện Dài Tác Giả (Storytelling)",
            comment_mode=CommentMode.AUTHOR_ONLY.value,
            max_comments=10,
            voice_speed=1.15,
            voice_assign_mode=VoiceAssignMode.SINGLE.value,
            selected_voices=["edge:vi-VN-NamMinhNeural"],
            media=MediaConfig(
                bg_video_dir=str(sample_root / "bg_grid"),
                sub_video_dir=str(sample_root / "sub_videos"),
                bgm_dir=str(sample_root / "bgm"),
                sfx_dir=str(sample_root / "sfx"),
                bgm_enabled=True,
                bgm_volume_pct=18,
                sfx_enabled=False,
                sfx_volume_pct=0,
            ),
            layout=LayoutConfig(
                card_x_pct=50.0,
                card_y_pct=34.0,
                card_scale_pct=110.0,
                card_radius_px=12,
                card_theme="dark",
                sub_enabled=True,
                sub_x_pct=50.0,
                sub_y_pct=68.0,
                sub_w_pct=88.0,
                sub_h_pct=24.0,
                sub_radius_px=12,
            ),
        ),
        PresetProfile(
            name="Bình Luận Hài Meme (Có SFX Chuyển Cảnh)",
            comment_mode=CommentMode.TOP_LIKES_NO_AUTHOR.value,
            max_comments=8,
            voice_speed=1.25,
            voice_assign_mode=VoiceAssignMode.RANDOM.value,
            selected_voices=[
                "capcut:BV421_vivn_streaming",
                "capcut:BV074_streaming",
                "capcut:BV075_streaming_vibrato_dsp",
                "capcut:BV560_streaming",
            ],
            media=MediaConfig(
                bg_video_dir=str(sample_root / "bg_grid"),
                sub_video_dir=str(sample_root / "sub_videos"),
                bgm_dir=str(sample_root / "bgm"),
                sfx_dir=str(sample_root / "sfx"),
                bgm_enabled=True,
                bgm_volume_pct=20,
                sfx_enabled=True,
                sfx_volume_pct=40,
            ),
            layout=LayoutConfig(),
        ),
    ]
