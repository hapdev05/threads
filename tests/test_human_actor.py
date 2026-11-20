"""Unit tests for uploaders/human_actor.py and multi_uploader persona mapping."""
from __future__ import annotations

from pathlib import Path
import random
import statistics
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from uploaders.human_actor import HumanActor, HumanPersona
from uploaders.multi_uploader import UnifiedPostConfig, map_to_tiktok, map_to_youtube


class _FakeMouse:
    def __init__(self) -> None:
        self.moves: list[tuple[float, float]] = []
        self.events: list[str] = []
        self.wheels: list[tuple[float, float]] = []

    def move(self, x: float, y: float) -> None:
        self.moves.append((x, y))

    def down(self) -> None:
        self.events.append("down")

    def up(self) -> None:
        self.events.append("up")

    def wheel(self, dx: float, dy: float) -> None:
        self.wheels.append((dx, dy))


class _FakeKeyboard:
    def __init__(self) -> None:
        self.buffer: list[str] = []
        self.events: list[tuple[str, str]] = []

    def down(self, key: str) -> None:
        self.events.append(("down", key))
        if key != "Shift":
            self.buffer.append(key)

    def up(self, key: str) -> None:
        self.events.append(("up", key))

    def press(self, key: str) -> None:
        self.events.append(("press", key))
        if key == "Backspace":
            if self.buffer:
                self.buffer.pop()
        elif key == "Enter":
            self.buffer.append("\n")
        elif key in ("Meta+a", "Control+a"):
            pass
        elif len(key) == 1:
            self.buffer.append(key)

    def insert_text(self, text: str) -> None:
        self.events.append(("insert_text", text))
        self.buffer.extend(list(text))

    @property
    def text(self) -> str:
        return "".join(self.buffer)


class _FakeLocator:
    def __init__(self, box: dict[str, float]) -> None:
        self._box = box
        self.clicked_direct = False

    def bounding_box(self, timeout: int = 10000) -> dict[str, float]:
        return dict(self._box)

    def scroll_into_view_if_needed(self, timeout: int = 10000) -> None:
        pass

    def click(self, timeout: int = 15000) -> None:
        self.clicked_direct = True


class _FakePage:
    def __init__(self, engine_name: str = "firefox") -> None:
        self.mouse = _FakeMouse()
        self.keyboard = _FakeKeyboard()
        self.viewport_size = {"width": 1280, "height": 800}

        class _BType:
            name = engine_name

        class _Browser:
            browser_type = _BType()

        class _Ctx:
            browser = _Browser()

        self.context = _Ctx()


class TestHumanActor(unittest.TestCase):
    def test_persona_deterministic_generation_and_roundtrip(self) -> None:
        p1 = HumanPersona.generate(seed="profile-abc")
        p2 = HumanPersona.generate(seed="profile-abc")
        self.assertEqual(p1.to_dict(), p2.to_dict())
        self.assertEqual(HumanPersona.from_dict(p1.to_dict()).to_dict(), p1.to_dict())

    def test_click_gaussian_offset_and_dwell_variance(self) -> None:
        page = _FakePage("firefox")
        sleeps: list[float] = []
        actor = HumanActor(
            page,
            HumanPersona.generate(seed="click-test"),
            rng=random.Random(42),
            sleep_fn=sleeps.append,
        )
        box = {"x": 100.0, "y": 200.0, "width": 120.0, "height": 40.0}
        loc = _FakeLocator(box)

        coords: list[tuple[float, float]] = []
        for _ in range(80):
            pt = actor.click(loc, ensure_visible=False)
            self.assertIsNotNone(pt)
            tx, ty = pt  # type: ignore[misc]
            self.assertGreaterEqual(tx, box["x"] + box["width"] * 0.22 - 1e-6)
            self.assertLessEqual(tx, box["x"] + box["width"] * 0.78 + 1e-6)
            self.assertGreaterEqual(ty, box["y"] + box["height"] * 0.22 - 1e-6)
            self.assertLessEqual(ty, box["y"] + box["height"] * 0.78 + 1e-6)
            coords.append((tx, ty))

        # Must not repeatedly hit the exact geometric center
        center_hits = sum(1 for x, y in coords if abs(x - 160.0) < 0.01 and abs(y - 220.0) < 0.01)
        self.assertEqual(center_hits, 0)
        self.assertGreater(statistics.stdev(sleeps), 0.0)
        # Camoufox engine issues 1 primary move per click (+ occasional 1-2px micro-tremor)
        self.assertGreaterEqual(len(page.mouse.moves), 80)

    def test_real_shift_modifier_and_opposite_hand_rollover(self) -> None:
        page = _FakePage("firefox")
        persona = HumanPersona.generate(seed="biometric-kb")
        persona.typo_rate = 0.0
        persona.rollover_prob = 1.0  # Force rollover on opposite-hand bigrams
        actor = HumanActor(page, persona, rng=random.Random(55), sleep_fn=lambda _: None)

        sample = "The #Test and their"
        mode = actor.type_text(None, sample, allow_typos=False, paste_threshold=200)
        self.assertEqual(mode, "typed")
        self.assertEqual(page.keyboard.text, sample)

        # Verify Shift down/up wraps uppercase/symbol characters cleanly and never sticks
        shift_downs = [e for e in page.keyboard.events if e == ("down", "Shift")]
        shift_ups = [e for e in page.keyboard.events if e == ("up", "Shift")]
        self.assertEqual(len(shift_downs), 3)  # 'T', '#', 'T'
        self.assertEqual(len(shift_ups), 3)

        # Verify at least one N-key rollover occurred (two consecutive 'down' events before 'up')
        has_rollover = any(
            page.keyboard.events[i][0] == "down"
            and page.keyboard.events[i][1] != "Shift"
            and page.keyboard.events[i + 1][0] == "down"
            and page.keyboard.events[i + 1][1] != "Shift"
            for i in range(len(page.keyboard.events) - 1)
        )
        self.assertTrue(has_rollover)

    def test_long_move_overshoot_and_micro_tremor(self) -> None:
        page = _FakePage("firefox")
        persona = HumanPersona.generate(seed="overshoot-test")
        persona.overshoot_prob = 1.0
        persona.micro_tremor_prob = 1.0
        actor = HumanActor(page, persona, rng=random.Random(9), sleep_fn=lambda _: None)

        # First click sets starting mouse pos on left side
        actor.click(_FakeLocator({"x": 40.0, "y": 100.0, "width": 80.0, "height": 40.0}), ensure_visible=False)
        moves_before = len(page.mouse.moves)

        # Long move (> 260px) should trigger overshoot + target + micro-tremor (3 moves)
        actor.click(_FakeLocator({"x": 700.0, "y": 420.0, "width": 100.0, "height": 44.0}), ensure_visible=False)
        self.assertEqual(len(page.mouse.moves) - moves_before, 3)

    def test_review_before_submit_moves_and_pauses(self) -> None:
        page = _FakePage("firefox")
        sleeps: list[float] = []
        actor = HumanActor(page, rng=random.Random(3), sleep_fn=sleeps.append)
        actor.review_before_submit()
        self.assertGreaterEqual(len(page.mouse.moves), 1)
        self.assertGreaterEqual(sum(sleeps), 0.5)

    def test_chromium_engine_generates_multi_step_bezier_path(self) -> None:
        page = _FakePage("chromium")
        actor = HumanActor(page, rng=random.Random(7), sleep_fn=lambda _: None)
        self.assertEqual(actor.engine, "chromium")
        loc = _FakeLocator({"x": 400.0, "y": 350.0, "width": 100.0, "height": 40.0})
        actor.click(loc, ensure_visible=False)
        self.assertGreaterEqual(len(page.mouse.moves), 12)

    def test_ascii_typing_with_high_typo_rate_produces_exact_text(self) -> None:
        page = _FakePage("firefox")
        persona = HumanPersona.generate(seed="typo-test")
        persona.typo_rate = 0.25  # Force plenty of typos to test correction logic
        sleeps: list[float] = []
        actor = HumanActor(page, persona, rng=random.Random(123), sleep_fn=sleeps.append)

        sample = "Hello world! Testing human typing #camoufox"
        mode = actor.type_text(None, sample, allow_typos=True, paste_threshold=200)
        self.assertEqual(mode, "typed")
        self.assertEqual(page.keyboard.text, sample)
        self.assertTrue(any(ev == ("press", "Backspace") for ev in page.keyboard.events))
        self.assertGreater(statistics.stdev(sleeps), 0.0)

    def test_vietnamese_and_long_text_use_hybrid_paste_and_match_exact_text(self) -> None:
        page = _FakePage("firefox")
        actor = HumanActor(page, rng=random.Random(99), sleep_fn=lambda _: None)

        vn_text = "Hướng dẫn tối ưu video TikTok chuẩn nét 2026 #tiktok #xuhuong"
        mode = actor.type_text(None, vn_text, is_contenteditable=True)
        self.assertEqual(mode, "hybrid_paste")
        self.assertEqual(page.keyboard.text, vn_text)

    def test_scroll_by_preserves_total_delta(self) -> None:
        page = _FakePage("firefox")
        actor = HumanActor(page, rng=random.Random(11), sleep_fn=lambda _: None)
        actor.scroll_by(420.0)
        self.assertGreaterEqual(len(page.mouse.wheels), 3)
        total_dy = sum(dy for _, dy in page.mouse.wheels)
        self.assertAlmostEqual(total_dy, 420.0, places=4)

    def test_multi_uploader_passes_persona_to_platform_configs(self) -> None:
        persona = HumanPersona.generate(seed="p-1").to_dict()
        unified = UnifiedPostConfig(
            video_path="dummy.mp4",
            title="Test",
            youtube_channel_id="UC123",
            persona=persona,
            enable_humanize=True,
            enable_warmup=True,
        )
        yt = map_to_youtube(unified)
        tt = map_to_tiktok(unified)
        self.assertEqual(yt.persona, persona)
        self.assertTrue(yt.enable_warmup)
        self.assertEqual(tt.persona, persona)
        self.assertTrue(tt.enable_warmup)


if __name__ == "__main__":
    unittest.main()
