"""Ready-made caption styles for short-form platforms."""
from __future__ import annotations

from dataclasses import replace

from .ass import AssStyle

PRESETS: dict[str, AssStyle] = {
    "tiktok": AssStyle(name="TikTok", font="Be Vietnam Pro", size=72, outline=4.0, margin_v=420),
    "shorts": AssStyle(name="Shorts", font="Roboto", size=68, outline=3.5, margin_v=360),
    "reels": AssStyle(name="Reels", font="Inter", size=66, outline=3.0, margin_v=380),
    "threads": AssStyle(
        name="Threads",
        font="Be Vietnam Pro",
        size=60,
        secondary="#1D9BF0",
        outline=2.5,
        shadow=1.0,
        margin_v=300,
    ),
    "landscape": AssStyle(name="Landscape", font="Arial", size=48, outline=2.0, margin_v=60),
}

CANVAS: dict[str, tuple[int, int]] = {
    "tiktok": (1080, 1920),
    "shorts": (1080, 1920),
    "reels": (1080, 1920),
    "threads": (1080, 1920),
    "landscape": (1920, 1080),
}


def get_preset(name: str, **overrides) -> AssStyle:
    """Return a fresh copy of a preset, optionally overriding fields."""
    key = name.lower()
    if key not in PRESETS:
        raise KeyError(f"unknown preset {name!r}; choose from {', '.join(sorted(PRESETS))}")
    return replace(PRESETS[key], **overrides)


def canvas_for(name: str) -> tuple[int, int]:
    return CANVAS[name.lower()]
