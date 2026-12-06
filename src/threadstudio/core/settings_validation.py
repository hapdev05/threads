"""Validate settings and nested presets, using the limits from the desktop UI."""
from __future__ import annotations

import math
from typing import Any

from .models import CommentMode, PresetProfile, VoiceAssignMode

LIMITS = {
    "max_comments": (1, 25), "voice_speed": (0.75, 1.8),
    "max_scrape_workers": (1, 6), "max_render_workers": (1, 6),
    "max_ai_workers": (1, 12), "max_tts_workers": (1, 12),
    "bgm_volume_pct": (0, 100), "sfx_volume_pct": (0, 100),
    "card_x_pct": (5, 95), "card_y_pct": (5, 95),
    "sub_x_pct": (5, 95), "sub_y_pct": (5, 95),
    "card_scale_pct": (50, 122), "sub_w_pct": (25, 100), "sub_h_pct": (12, 65),
    "card_radius_px": (0, 48), "sub_radius_px": (0, 48),
}
CHOICES = {
    "theme": {"light", "dark", "high-contrast"},
    "card_theme": {"light", "dark"},
    "sub_fit": {"cover", "contain"},
    "comment_mode": {mode.value for mode in CommentMode},
    "voice_assign_mode": {mode.value for mode in VoiceAssignMode},
}


def _field(key: str, value: Any, default: Any) -> Any:
    if key == "selected_voices":
        if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
            raise ValueError
        return list(value)
    if type(default) in (int, float):
        # Older versions accepted numeric strings. Never coerce booleans.
        if type(value) not in (str, int, float):
            raise ValueError
        number = float(value)
        low, high = LIMITS[key]
        if not math.isfinite(number) or not low <= number <= high:
            raise ValueError
        if type(default) is int and not number.is_integer():
            raise ValueError
        return type(default)(number)
    if type(value) is not type(default):
        raise ValueError
    if isinstance(value, str) and ("\x00" in value or (key == "name" and not value.strip())):
        raise ValueError
    if key in CHOICES and value not in CHOICES[key]:
        raise ValueError
    return value


def normalize(raw: Any, defaults: dict, errors: list[str], prefix: str = "") -> dict:
    """Return known fields only. Report paths without recording input values."""
    result = dict(defaults)
    if not isinstance(raw, dict):
        errors.append(prefix or "settings")
        return result
    for key, default in defaults.items():
        if key not in raw:
            continue
        value = raw[key]
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(default, dict):
            result[key] = normalize(value, default, errors, path)
        elif key == "presets":
            if not isinstance(value, list):
                errors.append(path)
                continue
            presets = []
            for index, item in enumerate(value):
                label = f"{path}[{index}]"
                if not isinstance(item, dict):
                    errors.append(label)
                    continue
                preset = PresetProfile(name="Mặc định").to_dict()
                presets.append(normalize(item, preset, errors, label))
            result[key] = presets or default
        else:
            try:
                result[key] = _field(key, value, default)
            except (ValueError, OverflowError):
                errors.append(path)
    return result
