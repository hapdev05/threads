"""Human-like behavioral simulation layer for Playwright (Camoufox & Chromium/Donut).

Provides:
- HumanPersona: persistent per-profile behavioral parameters (typing speed, typo rate,
  mouse speed, click dwell time, scroll style, warmup/cooldown preferences).
- HumanActor: drop-in interaction helper wrapping a sync Playwright Page with:
  * Gaussian click offset (avoiding robotic 50/50 center clicks) + hover & dwell time
  * Engine-aware mouse movement (defers curve to Camoufox C++ humanize; uses Cubic Bezier
    for Chromium/Donut to avoid double-humanization)
  * Log-normal typing cadence with QWERTY neighbor typos + Hybrid Paste for long/Vietnamese text
  * Inertial wheel scrolling, reading pauses, idle cursor drift, and lightweight warmup/cooldown
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import math
from pathlib import Path
import random
import sys
import time
from typing import Any, Callable, Literal, Union

from playwright.sync_api import Locator, Page

Target = Union[str, Locator]

_QWERTY_NEIGHBORS: dict[str, str] = {
    "a": "qwsz",
    "b": "vghn",
    "c": "xdfv",
    "d": "erfcxs",
    "e": "wsdr",
    "f": "rtgvcd",
    "g": "tyhbvf",
    "h": "yujnbg",
    "i": "ujko",
    "j": "uikmnh",
    "k": "iolmj",
    "l": "opk",
    "m": "njk",
    "n": "bhjm",
    "o": "iklp",
    "p": "ol",
    "q": "wa",
    "r": "edft",
    "s": "wedxza",
    "t": "rfgy",
    "u": "yhji",
    "v": "cfgb",
    "w": "qase",
    "x": "zsdc",
    "y": "tghu",
    "z": "asx",
}

_SHIFT_CHARS = set('ABCDEFGHIJKLMNOPQRSTUVWXYZ~!@#$%^&*()_+{}|:"<>?')
_PAUSE_PUNCTUATION = set(".,!?;:\n")
_LEFT_HAND_KEYS = set("qwertasdfgzxcvb12345")
_RIGHT_HAND_KEYS = set("yuiophjklnm67890")
_FINGER_MAP: dict[str, int] = {
    "q": 0, "a": 0, "z": 0, "1": 0,
    "w": 1, "s": 1, "x": 1, "2": 1,
    "e": 2, "d": 2, "c": 2, "3": 2,
    "r": 3, "f": 3, "v": 3, "t": 3, "g": 3, "b": 3, "4": 3, "5": 3,
    "y": 4, "h": 4, "n": 4, "u": 4, "j": 4, "m": 4, "6": 4, "7": 4,
    "i": 5, "k": 5, "8": 5,
    "o": 6, "l": 6, "9": 6,
    "p": 7, "0": 7,
}


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _is_plain_ascii_typable(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if ch == "\n":
            continue
        if code < 32 or code > 126:
            return False
    return True


@dataclass
class HumanPersona:
    """Consistent behavioral traits persisted per browser profile."""

    version: int = 1
    seed: str = ""
    typing_wpm: float = 52.0
    key_hold_ms_mean: float = 72.0
    key_hold_ms_sigma: float = 0.25
    typo_rate: float = 0.022
    paste_threshold: int = 120
    mouse_speed_max: float = 1.65
    click_hover_ms_range: tuple[int, int] = (75, 210)
    click_dwell_ms_mean: float = 88.0
    scroll_burst_steps_range: tuple[int, int] = (4, 7)
    scroll_reverse_prob: float = 0.14
    think_scale: float = 1.0
    overshoot_prob: float = 0.28
    rollover_prob: float = 0.28
    micro_tremor_prob: float = 0.45
    warmup_enabled: bool = True
    warmup_seconds_range: tuple[int, int] = (20, 45)
    cooldown_seconds_range: tuple[int, int] = (12, 25)

    @classmethod
    def default(cls) -> "HumanPersona":
        return cls()

    @classmethod
    def generate(cls, seed: str | None = None) -> "HumanPersona":
        seed_str = seed or f"{time.time_ns()}-{random.getrandbits(32)}"
        digest = int(hashlib.sha256(seed_str.encode("utf-8")).hexdigest()[:16], 16)
        rng = random.Random(digest)

        hover_lo = rng.randint(60, 110)
        hover_hi = rng.randint(max(hover_lo + 70, 160), 260)
        steps_lo = rng.randint(3, 5)
        steps_hi = rng.randint(max(steps_lo + 2, 6), 8)
        warm_lo = rng.randint(18, 28)
        warm_hi = rng.randint(max(warm_lo + 12, 35), 55)
        cool_lo = rng.randint(10, 16)
        cool_hi = rng.randint(max(cool_lo + 8, 20), 30)

        return cls(
            version=1,
            seed=seed_str,
            typing_wpm=round(rng.uniform(38.0, 72.0), 1),
            key_hold_ms_mean=round(rng.uniform(58.0, 92.0), 1),
            key_hold_ms_sigma=round(rng.uniform(0.20, 0.32), 2),
            typo_rate=round(rng.uniform(0.012, 0.032), 3),
            paste_threshold=rng.randint(100, 160),
            mouse_speed_max=round(rng.uniform(1.25, 2.15), 2),
            click_hover_ms_range=(hover_lo, hover_hi),
            click_dwell_ms_mean=round(rng.uniform(70.0, 115.0), 1),
            scroll_burst_steps_range=(steps_lo, steps_hi),
            scroll_reverse_prob=round(rng.uniform(0.08, 0.20), 2),
            think_scale=round(rng.uniform(0.85, 1.20), 2),
            overshoot_prob=round(rng.uniform(0.20, 0.36), 2),
            rollover_prob=round(rng.uniform(0.20, 0.38), 2),
            micro_tremor_prob=round(rng.uniform(0.35, 0.58), 2),
            warmup_enabled=True,
            warmup_seconds_range=(warm_lo, warm_hi),
            cooldown_seconds_range=(cool_lo, cool_hi),
        )

    def to_dict(self) -> dict[str, Any]:
        raw = asdict(self)
        raw["click_hover_ms_range"] = list(self.click_hover_ms_range)
        raw["scroll_burst_steps_range"] = list(self.scroll_burst_steps_range)
        raw["warmup_seconds_range"] = list(self.warmup_seconds_range)
        raw["cooldown_seconds_range"] = list(self.cooldown_seconds_range)
        return raw

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "HumanPersona":
        if not isinstance(data, dict) or not data:
            return cls.default()

        def _pair(key: str, default: tuple[int, int]) -> tuple[int, int]:
            val = data.get(key)
            if isinstance(val, (list, tuple)) and len(val) == 2:
                try:
                    a, b = int(val[0]), int(val[1])
                    return (min(a, b), max(a, b))
                except (TypeError, ValueError):
                    pass
            return default

        defaults = cls.default()
        return cls(
            version=int(data.get("version", defaults.version)),
            seed=str(data.get("seed", defaults.seed)),
            typing_wpm=float(data.get("typing_wpm", defaults.typing_wpm)),
            key_hold_ms_mean=float(data.get("key_hold_ms_mean", defaults.key_hold_ms_mean)),
            key_hold_ms_sigma=float(data.get("key_hold_ms_sigma", defaults.key_hold_ms_sigma)),
            typo_rate=float(data.get("typo_rate", defaults.typo_rate)),
            paste_threshold=int(data.get("paste_threshold", defaults.paste_threshold)),
            mouse_speed_max=float(data.get("mouse_speed_max", defaults.mouse_speed_max)),
            click_hover_ms_range=_pair("click_hover_ms_range", defaults.click_hover_ms_range),
            click_dwell_ms_mean=float(data.get("click_dwell_ms_mean", defaults.click_dwell_ms_mean)),
            scroll_burst_steps_range=_pair("scroll_burst_steps_range", defaults.scroll_burst_steps_range),
            scroll_reverse_prob=float(data.get("scroll_reverse_prob", defaults.scroll_reverse_prob)),
            think_scale=float(data.get("think_scale", defaults.think_scale)),
            overshoot_prob=float(data.get("overshoot_prob", defaults.overshoot_prob)),
            rollover_prob=float(data.get("rollover_prob", defaults.rollover_prob)),
            micro_tremor_prob=float(data.get("micro_tremor_prob", defaults.micro_tremor_prob)),
            warmup_enabled=bool(data.get("warmup_enabled", defaults.warmup_enabled)),
            warmup_seconds_range=_pair("warmup_seconds_range", defaults.warmup_seconds_range),
            cooldown_seconds_range=_pair("cooldown_seconds_range", defaults.cooldown_seconds_range),
        )

    @classmethod
    def load_or_create(cls, path: Path, seed: str | None = None) -> "HumanPersona":
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                return cls.from_dict(data)
            except Exception:
                pass
        persona = cls.generate(seed=seed)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(persona.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return persona


class HumanActor:
    """Human-like interaction wrapper around a sync Playwright Page."""

    def __init__(
        self,
        page: Page,
        persona: HumanPersona | dict[str, Any] | None = None,
        *,
        engine: Literal["auto", "camoufox", "chromium"] = "auto",
        enabled: bool = True,
        rng: random.Random | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self.page = page
        if isinstance(persona, HumanPersona):
            self.persona = persona
        elif isinstance(persona, dict):
            self.persona = HumanPersona.from_dict(persona)
        else:
            self.persona = HumanPersona.default()

        self.enabled = bool(enabled)
        self.engine = self._detect_engine() if engine == "auto" else engine
        self._rng = rng or random.Random()
        self._sleep = sleep_fn or time.sleep
        self._mouse_pos: tuple[float, float] | None = None

    def _detect_engine(self) -> Literal["camoufox", "chromium"]:
        try:
            browser = getattr(self.page.context, "browser", None)
            if browser is not None:
                btype = getattr(browser, "browser_type", None)
                name = str(getattr(btype, "name", "") or "").lower()
                if "firefox" in name:
                    return "camoufox"
                if "chromium" in name or "chrome" in name:
                    return "chromium"
        except Exception:
            pass
        return "camoufox"

    def _sleep_ms(self, ms: float) -> None:
        if ms > 0:
            self._sleep(ms / 1000.0)

    def _lognormal_ms(
        self,
        mean_ms: float,
        sigma: float = 0.30,
        *,
        min_ms: float = 15.0,
        max_ms: float = 5000.0,
    ) -> float:
        safe_mean = max(1.0, float(mean_ms))
        mu = math.log(safe_mean) - 0.5 * (sigma ** 2)
        val = math.exp(mu + sigma * self._rng.gauss(0.0, 1.0))
        return _clamp(val, min_ms, max_ms)

    def _viewport(self) -> tuple[int, int]:
        try:
            vp = self.page.viewport_size
            if vp and vp.get("width") and vp.get("height"):
                return int(vp["width"]), int(vp["height"])
        except Exception:
            pass
        return (1280, 800)

    def _resolve(self, target: Target) -> Locator:
        return self.page.locator(target) if isinstance(target, str) else target

    def _select_all_shortcut(self) -> str:
        return "Meta+a" if sys.platform == "darwin" else "Control+a"

    def _fitts_duration_ms(self, dist: float, target_width: float = 48.0) -> float:
        """Estimate human pointing movement duration via Fitts's Law: MT = a + b * log2(2D/W + 1)."""
        idx_diff = math.log2(2.0 * max(dist, 1.0) / max(target_width, 8.0) + 1.0)
        return _clamp(95.0 + 115.0 * idx_diff, 140.0, 1400.0)

    def _move_segment(self, tx: float, ty: float, *, target_width: float = 48.0) -> None:
        if self.engine == "camoufox" or not self.enabled:
            # Camoufox handles curved trajectories natively in C++ when humanize=True
            self.page.mouse.move(tx, ty)
            self._mouse_pos = (tx, ty)
            return

        # Chromium / Wayfern / Donut fallback: Cubic Bezier curve paced by Fitts's Law
        vw, vh = self._viewport()
        if self._mouse_pos is None:
            sx = self._rng.uniform(vw * 0.25, vw * 0.75)
            sy = self._rng.uniform(vh * 0.25, vh * 0.75)
        else:
            sx, sy = self._mouse_pos

        dist = math.hypot(tx - sx, ty - sy)
        fitts_ms = self._fitts_duration_ms(dist, target_width=target_width)
        steps = int(_clamp(dist / 24.0, 12, 32))
        step_ms = fitts_ms / max(steps, 1)

        dx, dy = tx - sx, ty - sy
        perp_x, perp_y = -dy, dx
        norm = math.hypot(perp_x, perp_y) or 1.0
        spread = min(dist * 0.22, 120.0)
        c1_off = self._rng.uniform(-spread, spread)
        c2_off = self._rng.uniform(-spread, spread)

        c1x = sx + dx * 0.30 + (perp_x / norm) * c1_off
        c1y = sy + dy * 0.30 + (perp_y / norm) * c1_off
        c2x = sx + dx * 0.72 + (perp_x / norm) * c2_off
        c2y = sy + dy * 0.72 + (perp_y / norm) * c2_off

        for i in range(1, steps + 1):
            raw_t = i / steps
            # Minimum-jerk 5th-order polynomial profile: 10t^3 - 15t^4 + 6t^5
            t = (10.0 * (raw_t ** 3)) - (15.0 * (raw_t ** 4)) + (6.0 * (raw_t ** 5))
            mt = 1.0 - t
            bx = (mt ** 3) * sx + 3 * (mt ** 2) * t * c1x + 3 * mt * (t ** 2) * c2x + (t ** 3) * tx
            by = (mt ** 3) * sy + 3 * (mt ** 2) * t * c1y + 3 * mt * (t ** 2) * c2y + (t ** 3) * ty
            self.page.mouse.move(bx, by)
            self._sleep_ms(step_ms * self._rng.uniform(0.7, 1.3))

        self._mouse_pos = (tx, ty)

    def _move_mouse(
        self,
        tx: float,
        ty: float,
        *,
        target_width: float = 48.0,
        allow_overshoot: bool = True,
    ) -> None:
        if (
            self.enabled
            and allow_overshoot
            and self._mouse_pos is not None
            and self.persona.overshoot_prob > 0
        ):
            sx, sy = self._mouse_pos
            dist = math.hypot(tx - sx, ty - sy)
            if dist > 260.0 and self._rng.random() < self.persona.overshoot_prob:
                vw, vh = self._viewport()
                ux, uy = (tx - sx) / dist, (ty - sy) / dist
                over_px = self._rng.uniform(8.0, 22.0)
                lateral_px = self._rng.uniform(-6.0, 6.0)
                ox = _clamp(tx + ux * over_px - uy * lateral_px, 4.0, max(10.0, vw - 4.0))
                oy = _clamp(ty + uy * over_px + ux * lateral_px, 4.0, max(10.0, vh - 4.0))
                self._move_segment(ox, oy, target_width=target_width)
                self._sleep_ms(self._rng.uniform(35.0, 85.0))

        self._move_segment(tx, ty, target_width=target_width)

    def think_pause(self, min_s: float = 0.5, max_s: float = 1.6) -> float:
        """Sleep for a log-normally distributed human reaction/thinking pause."""
        if not self.enabled:
            return 0.0
        lo = max(0.02, float(min_s))
        hi = max(lo + 0.05, float(max_s))
        mid = (lo + hi) * 0.45 * self.persona.think_scale
        delay_ms = self._lognormal_ms(mid * 1000.0, sigma=0.35, min_ms=lo * 1000.0, max_ms=hi * 1000.0)
        self._sleep_ms(delay_ms)
        return delay_ms / 1000.0

    def idle_drift(self) -> None:
        """Move the cursor naturally into the content area or make a subtle idle drift."""
        if not self.enabled:
            return
        vw, vh = self._viewport()
        if self._mouse_pos is None:
            tx = self._rng.uniform(vw * 0.28, vw * 0.72)
            ty = self._rng.uniform(vh * 0.25, vh * 0.68)
        else:
            cx, cy = self._mouse_pos
            tx = _clamp(cx + self._rng.uniform(-90.0, 90.0), 40.0, max(60.0, vw - 40.0))
            ty = _clamp(cy + self._rng.uniform(-70.0, 70.0), 40.0, max(60.0, vh - 40.0))
        try:
            self._move_mouse(tx, ty)
        except Exception:
            pass

    def scroll_by(self, delta_y: float) -> None:
        """Scroll vertically using multi-step inertial mouse wheel bursts."""
        if not self.enabled:
            self.page.mouse.wheel(0, delta_y)
            return

        lo_steps, hi_steps = self.persona.scroll_burst_steps_range
        steps = self._rng.randint(max(2, lo_steps), max(3, hi_steps))
        # Ease-out weights: faster initial flick, decelerating tail
        weights = [(steps - i) ** 1.35 for i in range(steps)]
        total_w = sum(weights) or 1.0

        remaining = float(delta_y)
        for idx, w in enumerate(weights):
            if idx == steps - 1:
                step_delta = remaining
            else:
                step_delta = (delta_y * w / total_w) * self._rng.uniform(0.9, 1.1)
                remaining -= step_delta
            self.page.mouse.wheel(0, step_delta)
            self._sleep_ms(self._rng.uniform(18.0, 52.0))

    def scroll_to_locator(self, locator: Locator, *, timeout: int = 10000) -> None:
        """Smoothly scroll an element into a comfortable viewing region."""
        try:
            box = locator.bounding_box(timeout=timeout)
        except Exception:
            box = None

        if box is None:
            try:
                locator.scroll_into_view_if_needed(timeout=timeout)
            except Exception:
                pass
            return

        _, vh = self._viewport()
        margin = min(110.0, vh * 0.16)
        elem_center_y = box["y"] + box["height"] * 0.5
        if margin <= elem_center_y <= (vh - margin):
            return

        desired_y = vh * self._rng.uniform(0.35, 0.58)
        delta = elem_center_y - desired_y
        try:
            self.scroll_by(delta)
            self._sleep_ms(self._rng.uniform(120.0, 280.0))
        except Exception:
            try:
                locator.scroll_into_view_if_needed(timeout=timeout)
            except Exception:
                pass

    def click(
        self,
        target: Target,
        *,
        ensure_visible: bool = True,
        small_target_safe: bool = True,
        timeout: int = 15000,
    ) -> tuple[float, float] | None:
        """Click an element with Gaussian off-center targeting, hover pause, and dwell time."""
        locator = self._resolve(target)
        if not self.enabled:
            locator.click(timeout=timeout)
            return None

        if ensure_visible:
            self.scroll_to_locator(locator, timeout=timeout)

        try:
            box = locator.bounding_box(timeout=timeout)
        except Exception:
            box = None

        if not box or box.get("width", 0) <= 0 or box.get("height", 0) <= 0:
            locator.click(timeout=timeout)
            return None

        w = float(box["width"])
        h = float(box["height"])
        if small_target_safe and min(w, h) < 24.0:
            lo, hi = 0.35, 0.65
        else:
            lo, hi = 0.22, 0.78

        rx = _clamp(self._rng.gauss(0.5, 0.14), lo, hi)
        ry = _clamp(self._rng.gauss(0.5, 0.14), lo, hi)
        # Avoid exact 0.5 / 0.5 robotic bullseye on normal-sized controls
        if abs(rx - 0.5) < 0.015 and w > 6.0:
            rx = _clamp(rx + (0.04 if self._rng.random() < 0.5 else -0.04), lo, hi)
        if abs(ry - 0.5) < 0.015 and h > 6.0:
            ry = _clamp(ry + (0.04 if self._rng.random() < 0.5 else -0.04), lo, hi)

        tx = float(box["x"]) + w * rx
        ty = float(box["y"]) + h * ry

        self._move_mouse(tx, ty, target_width=min(w, h))
        h_lo, h_hi = self.persona.click_hover_ms_range
        self._sleep_ms(self._rng.uniform(h_lo, h_hi))

        self.page.mouse.down()
        dwell_ms = self._lognormal_ms(
            self.persona.click_dwell_ms_mean,
            sigma=0.28,
            min_ms=42.0,
            max_ms=175.0,
        )
        # Physiological micro-tremor (1-2px) while pressing the mouse button
        if min(w, h) >= 18.0 and self._rng.random() < self.persona.micro_tremor_prob:
            half = dwell_ms * self._rng.uniform(0.35, 0.65)
            self._sleep_ms(half)
            jx = _clamp(tx + self._rng.uniform(-1.6, 1.6), float(box["x"]) + 2.0, float(box["x"]) + w - 2.0)
            jy = _clamp(ty + self._rng.uniform(-1.6, 1.6), float(box["y"]) + 2.0, float(box["y"]) + h - 2.0)
            self.page.mouse.move(jx, jy)
            self._mouse_pos = (jx, jy)
            self._sleep_ms(max(10.0, dwell_ms - half))
        else:
            self._sleep_ms(dwell_ms)
        self.page.mouse.up()
        return (tx, ty)

    def _press_single_char(self, ch: str) -> None:
        if ch == "\n":
            self.page.keyboard.press("Enter")
            return

        hold_ms = self._lognormal_ms(
            self.persona.key_hold_ms_mean,
            sigma=self.persona.key_hold_ms_sigma,
            min_ms=32.0,
            max_ms=135.0,
        )
        needs_shift = ch in _SHIFT_CHARS
        if needs_shift:
            self.page.keyboard.down("Shift")
            self._sleep_ms(self._rng.uniform(22.0, 58.0))
        try:
            self.page.keyboard.down(ch)
            self._sleep_ms(hold_ms)
            self.page.keyboard.up(ch)
        except Exception:
            self.page.keyboard.press(ch)
        finally:
            if needs_shift:
                self._sleep_ms(self._rng.uniform(25.0, 68.0))
                self.page.keyboard.up("Shift")

    def _same_hand_and_finger(self, c1: str, c2: str) -> tuple[bool, bool]:
        l1, l2 = c1.lower(), c2.lower()
        both_left = l1 in _LEFT_HAND_KEYS and l2 in _LEFT_HAND_KEYS
        both_right = l1 in _RIGHT_HAND_KEYS and l2 in _RIGHT_HAND_KEYS
        opposite_hands = (
            (l1 in _LEFT_HAND_KEYS and l2 in _RIGHT_HAND_KEYS)
            or (l1 in _RIGHT_HAND_KEYS and l2 in _LEFT_HAND_KEYS)
        )
        same_finger = (
            l1 != l2
            and l1 in _FINGER_MAP
            and l2 in _FINGER_MAP
            and _FINGER_MAP[l1] == _FINGER_MAP[l2]
        )
        return opposite_hands, same_finger

    def _type_human_ascii(self, text: str, *, allow_typos: bool = True) -> None:
        base_ms = 12000.0 / max(15.0, self.persona.typing_wpm)
        i = 0
        n = len(text)
        prev_ch = ""
        while i < n:
            ch = text[i]
            lower = ch.lower()

            # Occasional QWERTY neighbor typo + natural correction
            did_typo = False
            if (
                allow_typos
                and self.persona.typo_rate > 0
                and lower in _QWERTY_NEIGHBORS
                and self._rng.random() < self.persona.typo_rate
            ):
                did_typo = True
                wrong = self._rng.choice(_QWERTY_NEIGHBORS[lower])
                if ch.isupper():
                    wrong = wrong.upper()
                self._press_single_char(wrong)

                # 35% chance user types one more character before noticing the typo
                typed_extra = False
                if i + 1 < n and text[i + 1] != "\n" and self._rng.random() < 0.35:
                    self._sleep_ms(self._lognormal_ms(base_ms * 0.85, sigma=0.25, min_ms=35.0, max_ms=220.0))
                    self._press_single_char(text[i + 1])
                    typed_extra = True

                # Notice mistake -> pause -> Backspace -> resume
                self._sleep_ms(self._rng.uniform(165.0, 340.0))
                self.page.keyboard.press("Backspace")
                if typed_extra:
                    self._sleep_ms(self._rng.uniform(65.0, 125.0))
                    self.page.keyboard.press("Backspace")
                self._sleep_ms(self._rng.uniform(75.0, 155.0))

            # Opposite-hand Key-Rollover (N-key overlap): press next key before releasing current key
            if (
                not did_typo
                and i + 1 < n
                and ch not in _SHIFT_CHARS
                and text[i + 1] not in _SHIFT_CHARS
                and ch != "\n"
                and text[i + 1] != "\n"
                and self._same_hand_and_finger(ch, text[i + 1])[0]
                and self._rng.random() < self.persona.rollover_prob
            ):
                nxt = text[i + 1]
                hold1 = self._lognormal_ms(self.persona.key_hold_ms_mean, sigma=self.persona.key_hold_ms_sigma, min_ms=32.0, max_ms=120.0)
                hold2 = self._lognormal_ms(self.persona.key_hold_ms_mean, sigma=self.persona.key_hold_ms_sigma, min_ms=32.0, max_ms=120.0)
                overlap = self._rng.uniform(16.0, 44.0)
                try:
                    self.page.keyboard.down(ch)
                    self._sleep_ms(max(18.0, hold1 - overlap))
                    self.page.keyboard.down(nxt)
                    self._sleep_ms(overlap)
                    self.page.keyboard.up(ch)
                    self._sleep_ms(max(18.0, hold2 - overlap))
                    self.page.keyboard.up(nxt)
                except Exception:
                    self.page.keyboard.press(ch)
                    self.page.keyboard.press(nxt)

                flight_ms = self._lognormal_ms(base_ms * 0.80, sigma=0.32, min_ms=30.0, max_ms=380.0)
                if nxt == " ":
                    flight_ms += self._rng.uniform(35.0, 140.0)
                elif nxt in _PAUSE_PUNCTUATION:
                    flight_ms += self._rng.uniform(90.0, 260.0)
                self._sleep_ms(flight_ms)
                prev_ch = nxt
                i += 2
                continue

            self._press_single_char(ch)

            # Inter-key flight time adjusted by hand alternation & same-finger penalty
            flight_ms = self._lognormal_ms(base_ms, sigma=0.34, min_ms=35.0, max_ms=480.0)
            if prev_ch:
                opp_hand, same_finger = self._same_hand_and_finger(prev_ch, ch)
                if opp_hand:
                    flight_ms *= 0.78
                elif same_finger:
                    flight_ms += self._rng.uniform(35.0, 75.0)
            if ch in _SHIFT_CHARS:
                flight_ms += self._rng.uniform(25.0, 75.0)
            if ch == " ":
                flight_ms += self._rng.uniform(35.0, 140.0)
            elif ch in _PAUSE_PUNCTUATION:
                flight_ms += self._rng.uniform(90.0, 280.0)
            self._sleep_ms(flight_ms)
            prev_ch = ch
            i += 1

    def _insert_text_safely(self, text: str, *, is_contenteditable: bool = False) -> None:
        """Insert multiline or Unicode text cleanly without breaking Draft.js / Polymer."""
        lines = text.split("\n")
        for idx, line in enumerate(lines):
            if line:
                self.page.keyboard.insert_text(line)
            if idx < len(lines) - 1:
                self._sleep_ms(self._rng.uniform(60.0, 150.0))
                if is_contenteditable:
                    self.page.keyboard.press("Enter")
                else:
                    self.page.keyboard.press("Enter")
                self._sleep_ms(self._rng.uniform(70.0, 160.0))

    def type_text(
        self,
        target: Target | None,
        text: str,
        *,
        clear_first: bool = False,
        allow_typos: bool = True,
        paste_threshold: int | None = None,
        is_contenteditable: bool = False,
        timeout: int = 15000,
    ) -> str:
        """Type text naturally using log-normal keystrokes or Hybrid Paste for long/Unicode text.

        Returns the strategy used: 'typed', 'hybrid_paste', or 'direct'.
        """
        if target is not None:
            self.click(target, timeout=timeout)
            self._sleep_ms(self._rng.uniform(110.0, 260.0))

        if clear_first:
            self.page.keyboard.press(self._select_all_shortcut())
            self._sleep_ms(self._rng.uniform(70.0, 150.0))
            self.page.keyboard.press("Backspace")
            self._sleep_ms(self._rng.uniform(90.0, 200.0))

        if not text:
            return "direct"

        if not self.enabled:
            self._insert_text_safely(text, is_contenteditable=is_contenteditable)
            return "direct"

        threshold = self.persona.paste_threshold if paste_threshold is None else paste_threshold
        if len(text) <= threshold and _is_plain_ascii_typable(text):
            self._type_human_ascii(text, allow_typos=allow_typos)
            return "typed"

        # Hybrid Paste: insert main body cleanly (great for Vietnamese & long descriptions),
        # then type or pace out the short tail to produce genuine keystroke telemetry.
        head = text
        tail = ""
        if len(text) > 18 and " " in text:
            split_idx = text.rfind(" ", 0, max(1, len(text) - 4))
            if split_idx > 0 and (len(text) - split_idx) <= 22:
                head = text[: split_idx + 1]
                tail = text[split_idx + 1 :]

        self._insert_text_safely(head, is_contenteditable=is_contenteditable)
        if tail:
            self._sleep_ms(self._rng.uniform(220.0, 520.0))
            if _is_plain_ascii_typable(tail):
                self._type_human_ascii(tail, allow_typos=allow_typos)
            else:
                # Pace out Unicode tail word-by-word/segment-by-segment
                for seg in tail.split(" "):
                    if seg:
                        self.page.keyboard.insert_text(seg)
                        self._sleep_ms(self._rng.uniform(90.0, 210.0))
        return "hybrid_paste"

    def scroll_read(self, duration_sec: float = 15.0, *, direction: Literal["down", "up"] = "down") -> None:
        """Simulate natural reading & scrolling over a feed or page for ~duration_sec."""
        if not self.enabled or duration_sec <= 0:
            return

        sign = 1.0 if direction == "down" else -1.0
        elapsed = 0.0
        self.idle_drift()

        while elapsed < duration_sec:
            if self._rng.random() < self.persona.scroll_reverse_prob:
                delta = -sign * self._rng.uniform(90.0, 240.0)
            else:
                delta = sign * self._rng.uniform(220.0, 620.0)

            self.scroll_by(delta)
            pause = self.think_pause(1.2, 4.2)
            elapsed += max(0.5, pause + 0.35)
            if self._rng.random() < 0.35:
                self.idle_drift()

    def review_before_submit(self) -> None:
        """Simulate a brief human glance/hesitation over the form before clicking Publish/Post."""
        if not self.enabled:
            return
        vw, vh = self._viewport()
        try:
            rx = self._rng.uniform(vw * 0.25, vw * 0.68)
            ry = self._rng.uniform(vh * 0.20, vh * 0.48)
            self._move_mouse(rx, ry, allow_overshoot=False)
        except Exception:
            pass
        self.think_pause(0.9, 2.2)

    def warmup(self, platform: str = "generic", *, duration_sec: float | None = None) -> None:
        """Lightweight selector-free session warm-up (idle drift + scroll reading)."""
        if not self.enabled:
            return
        if duration_sec is None:
            if not self.persona.warmup_enabled:
                return
            lo, hi = self.persona.warmup_seconds_range
            duration_sec = self._rng.uniform(lo, hi)
        self.scroll_read(duration_sec=float(duration_sec))

    def cooldown(self, platform: str = "generic", *, duration_sec: float | None = None) -> None:
        """Keep session alive briefly after publishing with subtle cursor/scroll activity."""
        if not self.enabled:
            return
        if duration_sec is None:
            lo, hi = self.persona.cooldown_seconds_range
            duration_sec = self._rng.uniform(lo, hi)
        remaining = float(duration_sec)
        while remaining > 0:
            step = min(remaining, self.think_pause(2.5, 5.5) or 3.0)
            remaining -= step
            if self._rng.random() < 0.5:
                self.idle_drift()
