"""Integration & unit tests for Local API v1 (`/api/v1/threads/*` and `/api/v1/tts/*`)."""
from __future__ import annotations

from pathlib import Path
import struct
import sys
import tempfile
import unittest
import wave

from aiohttp.test_utils import AioHTTPTestCase

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from threadstudio.core.config import AppSettings
from threadstudio.services.threads_service import ThreadsService
from threadstudio.services.tts_service import TTSService
from threadstudio.tts.router import TTSRouter
from threadstudio.web.server import create_app
from threadstudio.web.v2.models import MediaAsset, ScrapedThread, ThreadNode


def _write_dummy_wav(path: Path, *, duration_sec: float = 0.5, sample_rate: int = 44100) -> None:
    """Create a valid PCM 16-bit stereo WAV file (>1KB) for testing."""
    path.parent.mkdir(parents=True, exist_ok=True)
    n_frames = int(sample_rate * duration_sec)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(struct.pack("<hh", 0, 0) * n_frames)


class _FakeTTSRouter(TTSRouter):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[str, str, float]] = []

    def synthesize_single(
        self,
        text: str,
        voice_full_id: str,
        out_wav: Path,
        *,
        speed: float = 1.20,
        should_abort=None,
    ) -> float:
        self.calls.append((text, voice_full_id, speed))
        _write_dummy_wav(out_wav, duration_sec=0.6)
        return 0.6


def _make_fake_scraper():
    def _fake_scrape(
        url: str,
        *,
        media_cache_dir: Path,
        comment_mode: str = "top_likes_with_author",
        max_comments: int = 8,
        min_likes: int = 2,
        scroll_rounds: int = 7,
    ) -> ScrapedThread:
        media_cache_dir.mkdir(parents=True, exist_ok=True)
        root_avatar = media_cache_dir / "root_avatar.jpg"
        root_img = media_cache_dir / "root_img_0.jpg"
        reply_vid = media_cache_dir / "reply_vid_0.mp4"
        root_avatar.write_bytes(b"avatar-bytes")
        root_img.write_bytes(b"image-bytes")
        reply_vid.write_bytes(b"video-bytes")

        reply_node = ThreadNode(
            node_id="c1_r1",
            role="reply",
            username="replier",
            raw_text="Reply có video",
            likes=10,
            media=[
                MediaAsset(
                    kind="video",
                    url="https://cdn.example/v.mp4",
                    local_path=str(reply_vid),
                    duration_sec=4.2,
                )
            ],
        )
        top_comment = ThreadNode(
            node_id="c1",
            role="comment",
            username="commenter",
            raw_text="Bình luận top",
            likes=55,
            children=[reply_node],
        )
        root = ThreadNode(
            node_id="root",
            role="root",
            username="author_one",
            is_author=True,
            avatar_url="https://cdn.example/a.jpg",
            avatar_local=str(root_avatar),
            raw_text=f"Bài viết test ({comment_mode}, max={max_comments})",
            likes=300,
            media=[
                MediaAsset(
                    kind="image",
                    url="https://cdn.example/i.jpg",
                    local_path=str(root_img),
                    width=1080,
                    height=1350,
                )
            ],
        )
        return ScrapedThread(
            slug="bai_viet_test",
            source_url=url,
            root=root,
            author_comments=[],
            top_comments=[top_comment],
        )

    return _fake_scrape


class TestLocalApiV1(AioHTTPTestCase):
    async def get_application(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        cfg = AppSettings(output_root=str(self.root / "output"))
        self.fake_router = _FakeTTSRouter()
        self.tts_svc = TTSService(cfg, project_root_dir=self.root, router=self.fake_router)
        self.threads_svc = ThreadsService(project_root_dir=self.root, scrape_fn=_make_fake_scraper())

        return create_app(
            settings=cfg,
            settings_path=self.root / "settings.json",
            threads_service=self.threads_svc,
            tts_service=self.tts_svc,
            register_default_providers=False,
        )

    async def tearDownAsync(self) -> None:
        await super().tearDownAsync()
        self._tmp.cleanup()

    async def test_tts_voices_include_descriptions(self) -> None:
        resp = await self.client.get("/api/v1/tts/voices")
        self.assertEqual(resp.status, 200)
        raw_body = await resp.text()
        self.assertIn("Giọng nữ", raw_body)
        self.assertNotIn("\\u00e0", raw_body)
        data = await resp.json()
        self.assertEqual(data["total"], len(data["voices"]))
        self.assertGreaterEqual(data["total"], 2)
        for voice in data["voices"]:
            self.assertTrue(voice["voice_id"])
            self.assertTrue(voice["provider"])
            self.assertIsInstance(voice["description"], str)
            self.assertGreater(len(voice["description"]), 10)

        resp_edge = await self.client.get("/api/v1/tts/voices?provider=edge")
        self.assertEqual(resp_edge.status, 200)
        edge_data = await resp_edge.json()
        self.assertEqual(edge_data["total"], 2)
        self.assertTrue(all(v["provider"] == "edge" for v in edge_data["voices"]))

    async def test_tts_synthesize_returns_json_relative_path_and_caches(self) -> None:
        bad_resp = await self.client.post(
            "/api/v1/tts/synthesize",
            json={"text": "", "voice_id": "edge:vi-VN-HoaiMyNeural"},
        )
        self.assertEqual(bad_resp.status, 400)
        bad_body = await bad_resp.json()
        self.assertEqual(bad_body["error"]["code"], "VALIDATION_ERROR")

        long_text = "Đây là đoạn văn bản dài hơn 280 ký tự. " * 12
        resp1 = await self.client.post(
            "/api/v1/tts/synthesize",
            json={"text": long_text, "voice_id": "edge:vi-VN-HoaiMyNeural"},
        )
        self.assertEqual(resp1.status, 200)
        body1 = await resp1.json()
        self.assertFalse(body1["cached"])
        self.assertEqual(body1["voice_id"], "edge:vi-VN-HoaiMyNeural")
        self.assertEqual(body1["duration_sec"], 0.6)
        self.assertTrue(body1["file_path"].startswith("storage/tts/tts_"))
        self.assertTrue(body1["file_path"].endswith(".wav"))
        self.assertFalse(Path(body1["file_path"]).is_absolute())
        self.assertTrue((self.root / body1["file_path"]).is_file())
        self.assertEqual(len(self.fake_router.calls), 1)

        resp2 = await self.client.post(
            "/api/v1/tts/synthesize",
            json={"text": long_text, "voice_id": "edge:vi-VN-HoaiMyNeural"},
        )
        self.assertEqual(resp2.status, 200)
        body2 = await resp2.json()
        self.assertTrue(body2["cached"])
        self.assertEqual(body2["file_path"], body1["file_path"])
        self.assertEqual(len(self.fake_router.calls), 1)

    async def test_threads_scrape_sync_downloads_media_with_relative_paths(self) -> None:
        bad_resp = await self.client.post(
            "/api/v1/threads/scrape",
            json={"url": "https://example.com/not-threads"},
        )
        self.assertEqual(bad_resp.status, 400)
        bad_body = await bad_resp.json()
        self.assertEqual(bad_body["error"]["code"], "VALIDATION_ERROR")

        resp = await self.client.post(
            "/api/v1/threads/scrape",
            json={
                "url": "https://www.threads.net/@author_one/post/C999999",
                "max_comments": 5,
            },
        )
        self.assertEqual(resp.status, 200)
        raw_body = await resp.text()
        self.assertIn("Bài viết test", raw_body)
        self.assertIn("Bình luận top", raw_body)
        self.assertNotIn("\\u00e0", raw_body)
        data = await resp.json()

        self.assertTrue(data["storage_dir"].startswith("storage/threads/"))
        self.assertFalse(Path(data["storage_dir"]).is_absolute())
        self.assertTrue(data["thread_json_path"].startswith("storage/threads/"))
        self.assertTrue((self.root / data["thread_json_path"]).is_file())

        self.assertNotIn("source_url", data["thread"])

        root = data["thread"]["root"]
        self.assertNotIn("avatar_url", root)
        self.assertTrue(root["avatar_local"].startswith("storage/threads/"))
        self.assertFalse(Path(root["avatar_local"]).is_absolute())
        self.assertTrue((self.root / root["avatar_local"]).is_file())

        self.assertNotIn("url", root["media"][0])
        root_media = root["media"][0]["local_path"]
        self.assertTrue(root_media.startswith("storage/threads/"))
        self.assertTrue((self.root / root_media).is_file())

        nested_reply_asset = data["thread"]["top_comments"][0]["children"][0]["media"][0]
        self.assertNotIn("url", nested_reply_asset)
        nested_reply_media = nested_reply_asset["local_path"]
        self.assertTrue(nested_reply_media.startswith("storage/threads/"))
        self.assertFalse(Path(nested_reply_media).is_absolute())
        self.assertTrue((self.root / nested_reply_media).is_file())


class TestTTSRouterExtensibility(unittest.TestCase):
    def test_register_provider_extensibility(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            router = TTSRouter()
            called: list[str] = []

            def _custom_provider(text: str, voice: str, dest: Path, speed: float, should_abort) -> None:
                called.append(f"{voice}:{text}:{speed}")
                _write_dummy_wav(dest, duration_sec=0.4)

            router.register_provider("custom", _custom_provider, uses_native_speed=True)
            out = Path(tmp) / "custom_out.wav"
            dur = router.synthesize_single("Hello custom", "custom:voice_1", out, speed=1.1)
            self.assertGreater(dur, 0)
            self.assertTrue(out.is_file())
            self.assertEqual(called, ["voice_1:Hello custom:1.1"])


if __name__ == "__main__":
    unittest.main()
