"""Unit and API integration tests for the Standalone Web Publisher Portal."""
from __future__ import annotations

import asyncio
from pathlib import Path
import sys
import tempfile
import time
import unittest

from aiohttp import FormData
from aiohttp.test_utils import AioHTTPTestCase

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from threadstudio.core.config import AppSettings
from threadstudio.core.models import LayoutConfig, SegmentItem, VideoJob
from threadstudio.services.browser_provider import load_dotenv_if_present, resolve_browser_headless
from threadstudio.services.channel_store import ChannelStore, SocialChannel
from threadstudio.services.publisher import PublishChannelResult
from threadstudio.web.card_renderer_pil import render_cards_for_job_pil
from threadstudio.web.generation_manager import GenerationManager
from threadstudio.web.job_manager import JobManager
from threadstudio.web.server import create_app
from threadstudio.web.upload_store import UploadStore


class TestUploadStore(unittest.TestCase):
    def test_upload_and_path_traversal_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            up_dir = root / "uploads"
            out_dir = root / "output"
            out_dir.mkdir(parents=True, exist_ok=True)
            sample_out = out_dir / "demo.mp4"
            sample_out.write_bytes(b"fake-mp4-data")

            store = UploadStore(upload_dir=up_dir, output_dir=out_dir)

            # Valid output listing & resolution
            listed = store.list_output_videos()
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0].source_id, "demo.mp4")

            # Path traversal must fail
            with self.assertRaises(FileNotFoundError):
                store.resolve_source("output", "../uploads/secret.mp4")

            with self.assertRaises(FileNotFoundError):
                store.resolve_source("upload", "../output")

            # Invalid extension rejected
            with self.assertRaises(ValueError):
                store.allocate_upload_target("malware.exe")

    def test_pure_pillow_card_renderer_has_zero_qt_dependency(self) -> None:
        from concurrent.futures import ThreadPoolExecutor

        with tempfile.TemporaryDirectory() as tmp:
            cards_dir = Path(tmp) / "cards"
            segs = [
                SegmentItem(
                    seg_id="s0",
                    is_root_post=True,
                    username="crab.4302948",
                    raw_text="Mình vừa đi một chuyến Đà Lạt về, sương mù đẹp cực kỳ mọi người ơi!",
                    likes=1540,
                    replies=82,
                    reposts=19,
                ),
                SegmentItem(
                    seg_id="s1",
                    is_root_post=False,
                    username="nguoila_oi",
                    raw_text="Cho mình xin lịch trình quán cà phê trên đồi với ạ!",
                    likes=320,
                ),
            ]
            layout = LayoutConfig(card_theme="light", card_radius_px=16, hide_username=False)
            with ThreadPoolExecutor(max_workers=2) as pool:
                pool.submit(render_cards_for_job_pil, segs, layout, cards_dir).result()

            for seg in segs:
                p = Path(seg.card_png_path)
                self.assertTrue(p.is_file())
                self.assertGreater(p.stat().st_size, 5000)

        self.assertNotIn("PyQt6", sys.modules)
        self.assertNotIn("fluent_blue", sys.modules)

    def test_browser_headless_env_and_dotenv(self) -> None:
        import os
        import threadstudio.services.browser_provider as bp

        old_loaded = bp._DOTENV_LOADED
        bp._DOTENV_LOADED = True
        old_bh = os.environ.pop("BROWSER_HEADLESS", None)
        old_h = os.environ.pop("HEADLESS", None)
        try:
            self.assertFalse(resolve_browser_headless(default=False))
            self.assertTrue(resolve_browser_headless(default=True))

            os.environ["BROWSER_HEADLESS"] = "true"
            self.assertTrue(resolve_browser_headless(default=False))

            os.environ["BROWSER_HEADLESS"] = "0"
            self.assertFalse(resolve_browser_headless(default=True))

            os.environ.pop("BROWSER_HEADLESS", None)
            with tempfile.TemporaryDirectory() as tmp:
                env_file = Path(tmp) / ".env"
                env_file.write_text("BROWSER_HEADLESS=1\n", encoding="utf-8")
                load_dotenv_if_present(env_file)
                self.assertTrue(resolve_browser_headless(default=False))
        finally:
            bp._DOTENV_LOADED = old_loaded
            os.environ.pop("BROWSER_HEADLESS", None)
            os.environ.pop("HEADLESS", None)
            if old_bh is not None:
                os.environ["BROWSER_HEADLESS"] = old_bh
            if old_h is not None:
                os.environ["HEADLESS"] = old_h


class TestWebPublisherAPI(AioHTTPTestCase):
    async def get_application(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)

        channels_file = root / "channels.json"
        self.channel_store = ChannelStore(path=channels_file)
        self.yt_ch = SocialChannel(
            platform="youtube",
            account_id="UC123",
            display_name="Test YouTube",
            profile_id="prof-1",
            provider_id="camoufox",
            handle="@testyt",
        )
        self.tt_ch = SocialChannel(
            platform="tiktok",
            account_id="tt_456",
            display_name="Test TikTok",
            profile_id="prof-1",
            provider_id="camoufox",
            handle="@testtt",
        )
        self.fb_ch = SocialChannel(
            platform="facebook",
            account_id="fb_789",
            display_name="Test FB",
            profile_id="prof-1",
            provider_id="camoufox",
        )
        self.channel_store.upsert_many([self.yt_ch, self.tt_ch, self.fb_ch])

        self.output_dir = root / "output"
        self.upload_store = UploadStore(
            upload_dir=root / "web_uploads",
            output_dir=self.output_dir,
        )

        self._call_count = 0
        self._last_video_path = None
        self._last_thumbnail_path = None

        def fake_publish(channels, request, *, max_workers=2, on_log=None):
            self._call_count += 1
            self._last_video_path = request.video_path
            self._last_thumbnail_path = request.thumbnail_path
            if not request.video_path or not Path(request.video_path).is_file():
                raise FileNotFoundError(f"Video file not found: {Path(request.video_path)}")
            if on_log:
                on_log(f"Running fake publish #{self._call_count} for {len(channels)} channels")
            results = []
            for ch in channels:
                if ch.platform == "youtube":
                    results.append(
                        PublishChannelResult(
                            channel=ch,
                            ok=True,
                            detail="Thành công (PUBLIC)",
                            video_link="https://youtu.be/dQw4w9WgXcQ",
                        )
                    )
                elif ch.platform == "tiktok" and self._call_count == 1:
                    results.append(
                        PublishChannelResult(
                            channel=ch,
                            ok=False,
                            detail="Simulated TikTok network error",
                        )
                    )
                else:
                    results.append(
                        PublishChannelResult(
                            channel=ch,
                            ok=True,
                            detail="Thành công (PUBLIC)",
                        )
                    )
            return results

        self.job_manager = JobManager(
            store_path=root / "web_jobs.json",
            max_concurrent_jobs=1,
            publish_fn=fake_publish,
        )

        dist_dir = root / "dist"
        dist_dir.mkdir(parents=True, exist_ok=True)
        (dist_dir / "index.html").write_text("<html><body>React Portal</body></html>", encoding="utf-8")

        settings = AppSettings(output_root=str(self.output_dir))
        self.gen_manager = GenerationManager(
            settings,
            emit_event=self.job_manager.emit_event,
        )

        return create_app(
            settings=settings,
            channel_store=self.channel_store,
            upload_store=self.upload_store,
            job_manager=self.job_manager,
            generation_manager=self.gen_manager,
            dist_dir=dist_dir,
            register_default_providers=False,
        )

    async def tearDownAsync(self) -> None:
        self._tmp.cleanup()

    async def test_full_upload_publish_and_retry_flow(self) -> None:
        # 1. SPA root serves index.html
        resp = await self.client.get("/")
        self.assertEqual(resp.status, 200)
        text = await resp.text()
        self.assertIn("React Portal", text)

        # 2. Channels list includes supported flag
        resp = await self.client.get("/api/channels")
        self.assertEqual(resp.status, 200)
        ch_data = await resp.json()
        by_plat = {c["platform"]: c for c in ch_data["channels"]}
        self.assertTrue(by_plat["youtube"]["supported"])
        self.assertTrue(by_plat["tiktok"]["supported"])
        self.assertFalse(by_plat["facebook"]["supported"])

        # 3. Multipart video upload
        form = FormData()
        form.add_field("file", b"fake-mp4-stream-content", filename="my_short.mp4", content_type="video/mp4")
        resp = await self.client.post("/api/uploads", data=form)
        self.assertEqual(resp.status, 201)
        up_data = await resp.json()
        upload_id = up_data["upload_id"]
        self.assertEqual(up_data["filename"], "my_short.mp4")

        # 4. Video preview works
        resp = await self.client.get(f"/api/media/preview?source_type=upload&source_id={upload_id}")
        self.assertEqual(resp.status, 200)
        self.assertEqual(await resp.read(), b"fake-mp4-stream-content")

        # 4b. Upload thumbnail & verify preview
        thumb_form = FormData()
        thumb_form.add_field("file", b"fake-png-bytes", filename="cover.png", content_type="image/png")
        resp = await self.client.post("/api/thumbnails", data=thumb_form)
        self.assertEqual(resp.status, 201)
        thumb_data = (await resp.json())["thumbnail"]
        thumb_id = thumb_data["thumbnail_id"]

        resp = await self.client.get(f"/api/thumbnails/preview?thumbnail_id={thumb_id}")
        self.assertEqual(resp.status, 200)
        self.assertEqual(await resp.read(), b"fake-png-bytes")

        # 5. Submit publish job (YT succeeds, TT fails -> partial)
        resp = await self.client.post(
            "/api/publish",
            json={
                "source_type": "upload",
                "source_id": upload_id,
                "channel_uids": [self.yt_ch.uid, self.tt_ch.uid],
                "title": "Demo Video",
                "description": "Test desc",
                "keywords": ["shorts", "demo"],
                "visibility": "PUBLIC",
                "thumbnail_id": thumb_id,
                "dry_run": True,
            },
        )
        self.assertEqual(resp.status, 202)
        job = (await resp.json())["job"]
        job_id = job["id"]

        # Poll until job finishes
        for _ in range(30):
            await asyncio.sleep(0.05)
            r = await self.client.get(f"/api/jobs/{job_id}")
            job = (await r.json())["job"]
            if job["status"] in ("completed", "partial", "failed"):
                break

        self.assertEqual(job["status"], "partial")
        self.assertIsNotNone(self._last_thumbnail_path)
        self.assertTrue(str(self._last_thumbnail_path).endswith("cover.png"))
        ch_map = {c["platform"]: c for c in job["channels"]}
        self.assertEqual(ch_map["youtube"]["status"], "success")
        self.assertEqual(ch_map["youtube"]["video_link"], "https://youtu.be/dQw4w9WgXcQ")
        self.assertEqual(ch_map["tiktok"]["status"], "error")

        # 6. Simulate legacy/reloaded job with cleared in-memory paths, then Retry failed channels
        self.job_manager._jobs[job_id].video_path = ""
        self.job_manager._jobs[job_id].thumbnail_path = None
        resp = await self.client.post(f"/api/jobs/{job_id}/retry")
        self.assertEqual(resp.status, 202)
        retry_job = (await resp.json())["job"]
        retry_id = retry_job["id"]

        for _ in range(30):
            await asyncio.sleep(0.05)
            r = await self.client.get(f"/api/jobs/{retry_id}")
            retry_job = (await r.json())["job"]
            if retry_job["status"] in ("completed", "partial", "failed"):
                break

        self.assertEqual(retry_job["status"], "completed")
        self.assertTrue(str(self._last_video_path).endswith("my_short.mp4"))
        self.assertTrue(str(self._last_thumbnail_path).endswith("cover.png"))
        self.assertEqual(len(retry_job["channels"]), 1)
        self.assertEqual(retry_job["channels"][0]["platform"], "tiktok")
        self.assertEqual(retry_job["channels"][0]["status"], "success")

    async def test_sidecar_json_and_generated_videos_grid_flow(self) -> None:
        # Create a fake rendered video + sidecar JSON via GenerationManager
        job_dir = self.output_dir / "threads-demo-001"
        job_dir.mkdir(parents=True, exist_ok=True)
        mp4_path = job_dir / "demo_story.mp4"
        mp4_path.write_bytes(b"fake-rendered-mp4")

        vjob = VideoJob(
            job_id="gen001",
            source_url="https://www.threads.com/@user/post/ABC123",
            title_slug="demo_story",
            total_duration_sec=18.5,
            segments=[
                SegmentItem(
                    seg_id="seg0",
                    is_root_post=True,
                    username="user",
                    raw_text="Bài viết Threads mẫu",
                    spoken_text="Bài viết Threads mẫu để test",
                )
            ],
        )
        sidecar = self.gen_manager.write_sidecar_for_job(vjob, mp4_path)
        self.assertTrue(sidecar.is_file())

        # GET /api/generated-videos returns clean DTO with status=pending
        resp = await self.client.get("/api/generated-videos")
        self.assertEqual(resp.status, 200)
        videos = (await resp.json())["videos"]
        self.assertEqual(len(videos), 1)
        self.assertEqual(videos[0]["publish_status"], "pending")
        self.assertEqual(videos[0]["video_rel_path"], "threads-demo-001/demo_story.mp4")

        # Publish that generated output video -> sidecar updates to published with video_link
        resp = await self.client.post(
            "/api/publish",
            json={
                "source_type": "output",
                "source_id": "threads-demo-001/demo_story.mp4",
                "channel_uids": [self.yt_ch.uid],
                "title": videos[0]["title"],
                "visibility": "PUBLIC",
                "dry_run": True,
            },
        )
        self.assertEqual(resp.status, 202)
        pub_job_id = (await resp.json())["job"]["id"]

        for _ in range(30):
            await asyncio.sleep(0.05)
            r = await self.client.get(f"/api/jobs/{pub_job_id}")
            if (await r.json())["job"]["status"] == "completed":
                break

        resp = await self.client.get("/api/generated-videos")
        videos_after = (await resp.json())["videos"]
        self.assertEqual(videos_after[0]["publish_status"], "published")
        self.assertIn("https://youtu.be/dQw4w9WgXcQ", videos_after[0]["published_links"])

    async def test_quota_exceeded_classification_cooldown_and_smart_retry(self) -> None:
        from threadstudio.services.publisher import classify_publish_error

        code_vi, detail_vi = classify_publish_error("Đã đạt giới hạn tải video lên hằng ngày — Đợi 24 giờ")
        self.assertEqual(code_vi, "quota_exceeded")
        self.assertIn("Đã hết lượt upload", detail_vi)

        code_en, _ = classify_publish_error("Daily upload limit reached")
        self.assertEqual(code_en, "quota_exceeded")

        # Prepare a dummy output video
        vdir = self.output_dir / "quota-demo"
        vdir.mkdir(parents=True, exist_ok=True)
        (vdir / "clip.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 512)

        attempt = {"n": 0}

        def quota_publish(channels, request, *, max_workers=2, on_log=None):
            attempt["n"] += 1
            out = []
            for ch in channels:
                if ch.platform == "youtube" and attempt["n"] == 1:
                    out.append(
                        PublishChannelResult(
                            channel=ch,
                            ok=False,
                            detail="Đã đạt giới hạn tải video lên hằng ngày",
                        )
                    )
                elif ch.platform == "tiktok" and attempt["n"] == 1:
                    out.append(
                        PublishChannelResult(
                            channel=ch,
                            ok=False,
                            detail="Temporary network timeout",
                        )
                    )
                else:
                    out.append(PublishChannelResult(channel=ch, ok=True, detail="Thành công (PRIVATE)"))
            return out

        self.job_manager._publish_fn = quota_publish

        resp = await self.client.post(
            "/api/publish",
            json={
                "source_type": "output",
                "source_id": "quota-demo/clip.mp4",
                "channel_uids": [self.yt_ch.uid, self.tt_ch.uid],
                "title": "Quota Test",
                "visibility": "PRIVATE",
                "dry_run": False,
            },
        )
        self.assertEqual(resp.status, 202)
        job_id = (await resp.json())["job"]["id"]

        for _ in range(30):
            await asyncio.sleep(0.05)
            r = await self.client.get(f"/api/jobs/{job_id}")
            job_data = (await r.json())["job"]
            if job_data["status"] == "failed":
                break

        ch_states = {c["platform"]: c for c in job_data["channels"]}
        self.assertEqual(ch_states["youtube"]["status"], "quota_exceeded")
        self.assertEqual(ch_states["youtube"]["error_code"], "quota_exceeded")
        self.assertEqual(ch_states["tiktok"]["status"], "error")

        # ChannelStore marks YouTube as quota_exhausted=True, TikTok=False
        ch_resp = await self.client.get("/api/channels")
        ch_by_plat = {c["platform"]: c for c in (await ch_resp.json())["channels"]}
        self.assertTrue(ch_by_plat["youtube"]["quota_exhausted"])
        self.assertFalse(ch_by_plat["tiktok"]["quota_exhausted"])

        # Default Smart Retry skips quota_exceeded YouTube and only retries technical-error TikTok
        retry_resp = await self.client.post(f"/api/jobs/{job_id}/retry")
        self.assertEqual(retry_resp.status, 202)
        retry_job = (await retry_resp.json())["job"]
        self.assertEqual([c["uid"] for c in retry_job["channels"]], [self.tt_ch.uid])

        for _ in range(30):
            await asyncio.sleep(0.05)
            r = await self.client.get(f"/api/jobs/{retry_job['id']}")
            if (await r.json())["job"]["status"] == "completed":
                break

        # Explicit retry with ?include_quota=1 retries quota_exceeded channel and clears cooldown on success
        quota_only_resp = await self.client.post(
            "/api/publish",
            json={
                "source_type": "output",
                "source_id": "quota-demo/clip.mp4",
                "channel_uids": [self.yt_ch.uid],
                "title": "Quota Clear Test",
                "visibility": "PRIVATE",
                "dry_run": False,
            },
        )
        qjob_id = (await quota_only_resp.json())["job"]["id"]
        for _ in range(30):
            await asyncio.sleep(0.05)
            r = await self.client.get(f"/api/jobs/{qjob_id}")
            if (await r.json())["job"]["status"] == "completed":
                break

        ch_resp2 = await self.client.get("/api/channels")
        ch_by_plat2 = {c["platform"]: c for c in (await ch_resp2.json())["channels"]}
        self.assertFalse(ch_by_plat2["youtube"]["quota_exhausted"])


if __name__ == "__main__":
    unittest.main()
