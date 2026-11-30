"""Explicit operations for a local settings file. No GUI dependencies."""
from __future__ import annotations

import json
from pathlib import Path

from .config import AppSettings, project_root, write_settings


# Only these fields travel between workspaces. Keep credentials, endpoints,
# reference audio, private text, output paths and media directories local.
PORTABLE = {
    "theme", "max_comments", "comment_mode", "voice_speed", "voice_assign_mode",
    "selected_voices", "require_review_default", "layout", "prefer_nvenc",
    "max_scrape_workers", "max_ai_workers", "max_tts_workers", "max_render_workers",
}
MIX = {"bgm_enabled", "bgm_volume_pct", "sfx_enabled", "sfx_volume_pct"}


def _read(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or not data:
        raise ValueError("Expected a nonempty JSON object")
    return data


class SettingsStore:
    def __init__(self, path: Path | None = None):
        self.path = path or project_root() / "user_data" / "settings.json"
        self.backup_path = self.path.with_suffix(self.path.suffix + ".bak")

    def read(self) -> AppSettings:
        raw = _read(self.path)
        if not raw.keys() & AppSettings.defaults().to_dict().keys():
            raise ValueError("No recognized settings")
        return AppSettings.from_dict(raw, strict=True)

    def backup(self) -> Path:
        """Keep a full private copy including local credentials."""
        settings = self.read()
        write_settings(self.backup_path, {"version": 1, "settings": settings.to_dict()})
        return self.backup_path

    def restore(self) -> None:
        snapshot = _read(self.backup_path)
        data = snapshot.get("settings")
        if type(snapshot.get("version")) is not int or snapshot["version"] != 1 or not isinstance(data, dict):
            raise ValueError("Invalid backup format")
        if not AppSettings.defaults().to_dict().keys() <= data.keys():
            raise ValueError("Incomplete backup")
        settings = AppSettings.from_dict(data, strict=True)
        settings.save(self.path)

    def reset(self) -> None:
        """Back up an existing valid file before replacing all settings."""
        if self.path.exists():
            self.backup()
        AppSettings.defaults().save(self.path)

    def export(self, target: Path) -> None:
        if target.exists() or target.is_symlink() or target.resolve() == self.backup_path.resolve():
            raise FileExistsError("Choose a new export file")
        data = self.read().to_dict()
        portable = {k: data[k] for k in sorted(PORTABLE)}
        portable["media"] = {k: data["media"][k] for k in sorted(MIX)}
        write_settings(target, {"version": 1, "preferences": portable})

    def import_file(self, source: Path) -> None:
        """Merge validated preferences, retaining local-only settings."""
        data = _read(source)
        values = data.get("preferences")
        if type(data.get("version")) is not int or data["version"] != 1 or not isinstance(values, dict) or not values:
            raise ValueError("Expected a version 1 preferences file")
        if values.keys() - PORTABLE - {"media"}:
            raise ValueError("Unsupported preference")
        mix = values.get("media", {})
        if not isinstance(mix, dict) or mix.keys() - MIX:
            raise ValueError("Unsupported media preference")
        existing = self.path.exists()
        current = self.read() if existing else AppSettings.defaults()
        merged = current.to_dict()
        merged.update({k: v for k, v in values.items() if k in PORTABLE})
        merged["media"].update(mix)
        updated = AppSettings.from_dict(merged, strict=True)
        if existing:
            self.backup()
        updated.save(self.path)

    @property
    def profiles_dir(self) -> Path:
        return self.path.parent / (self.path.name + ".profiles")

    def _profile(self, name: str) -> Path:
        if not (1 <= len(name) <= 60 and all(c.isalnum() or c in "-_" for c in name)):
            raise ValueError("Use 1-60 letters, numbers, dashes or underscores")
        return self.profiles_dir / f"profile-{name}.json"

    def save_profile(self, name: str) -> None:
        self.export(self._profile(name))

    def load_profile(self, name: str) -> None:
        self.import_file(self._profile(name))

    def list_profiles(self) -> list[str]:
        return sorted(p.stem[8:] for p in self.profiles_dir.glob("profile-*.json") if p.is_file())

    def check_paths(self) -> list[str]:
        """Return field names only. Do not create directories during a check."""
        settings = self.read()
        errors = []
        for key in ("bg_video_dir", "sub_video_dir", "bgm_dir", "sfx_dir"):
            if not Path(getattr(settings.media, key)).is_dir():
                errors.append("media." + key)
        for key in ("capcut_device_json", "vieneu_clone_ref_audio"):
            path = getattr(settings, key)
            if path and not Path(path).is_file():
                errors.append(key)
        if settings.output_root:
            output = Path(settings.output_root)
            if output.exists() and not output.is_dir():
                errors.append("output_root")
        return errors
