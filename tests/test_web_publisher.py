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
from threadstudio.web.card_renderer_skia import render_cards_for_job_skia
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

    def test_skia_card_renderer_renders_color_emoji_and_zero_qt_dependency(self) -> None:
        from concurrent.futures import ThreadPoolExecutor
        import numpy as np
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            cards_dir = Path(tmp) / "cards"
            segs = [
                SegmentItem(
                    seg_id="s0",
                    is_root_post=True,
                    username="crab.4302948",
                    raw_text="Mình vừa đi Đà Lạt về, sương mù đẹp cực kỳ 😭🔥🧎‍♀️🇻🇳!",
                    likes=1540,
                    replies=82,
                    reposts=19,
                ),
                SegmentItem(
                    seg_id="s1",
                    is_root_post=False,
                    username="nguoila_oi",
                    raw_text="Cho mình xin lịch trình quán cà phê trên đồi với ạ ❤️🤣👍!",
                    likes=320,
                ),
            ]
            layout = LayoutConfig(card_theme="light", card_radius_px=16, hide_username=False)
            with ThreadPoolExecutor(max_workers=2) as pool:
                pool.submit(render_cards_for_job_skia, segs, layout, cards_dir).result()

            for seg in segs:
                p = Path(seg.card_png_path)
                self.assertTrue(p.is_file())
                self.assertGreater(p.stat().st_size, 5000)
                # Verify color emoji pixels exist (not grayscale-only tofu boxes)
                arr = np.array(Image.open(p).convert("RGB"))
                chroma = np.max(arr, axis=2) - np.min(arr, axis=2)
                self.assertGreater(int(np.sum(chroma > 25)), 120)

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
            thumbnail_dir=root / "web_thumbnails",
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
        await super().tearDownAsync()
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

    async def test_threads_output_thumbnails_ordering_filtering_and_contain_publish(self) -> None:
        import json
        import urllib.parse
        from PIL import Image

        job_dir = self.output_dir / "threads-thumb-demo"
        cache_dir = job_dir / "media-cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        (job_dir / "clip.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 256)

        avatar_img = cache_dir / "root_avatar_1.jpg"
        post_img = cache_dir / "root_img_0.jpg"
        cmt1_img = cache_dir / "cmt_01_img_0.jpg"
        cmt2_img = cache_dir / "cmt_02_img_0.jpg"

        Image.new("RGB", (150, 150), (10, 10, 10)).save(avatar_img, format="JPEG")
        Image.new("RGB", (800, 500), (200, 40, 40)).save(post_img, format="JPEG")
        Image.new("RGB", (600, 600), (40, 200, 40)).save(cmt1_img, format="JPEG")
        Image.new("RGB", (400, 400), (40, 40, 200)).save(cmt2_img, format="JPEG")

        # Put comment first in JSON order to verify root post still sorts first, and disabled comment is filtered out
        reviewed_segments = [
            {
                "seg_id": "cmt_01",
                "is_root_post": False,
                "username": "commenter_ok",
                "enabled": True,
                "image_locals": [str(cmt1_img)],
            },
            {
                "seg_id": "cmt_02",
                "is_root_post": False,
                "username": "commenter_disabled",
                "enabled": False,
                "image_locals": [str(cmt2_img)],
            },
            {
                "seg_id": "root",
                "is_root_post": True,
                "username": "author_root",
                "enabled": True,
                "avatar_local": str(avatar_img),
                "image_locals": [str(avatar_img), str(post_img)],
            },
        ]
        (job_dir / "content-reviewed.json").write_text(
            json.dumps(reviewed_segments, ensure_ascii=False),
            encoding="utf-8",
        )

        # 1. List thumbnails -> root post image first, enabled comment second, disabled & avatar excluded
        resp = await self.client.get("/api/outputs/thumbnails?source_id=threads-thumb-demo/clip.mp4")
        self.assertEqual(resp.status, 200)
        thumbs = (await resp.json())["thumbnails"]
        self.assertEqual(len(thumbs), 2)
        self.assertEqual(thumbs[0]["source_kind"], "post")
        self.assertEqual(thumbs[0]["filename"], "root_img_0.jpg")
        self.assertEqual(thumbs[1]["source_kind"], "comment")
        self.assertEqual(thumbs[1]["filename"], "cmt_01_img_0.jpg")

        # 2. Preview endpoint serves original image and blocks traversal
        thumb_id = thumbs[0]["thumbnail_id"]
        prev_resp = await self.client.get(
            f"/api/thumbnails/preview?thumbnail_id={urllib.parse.quote(thumb_id, safe='')}"
        )
        self.assertEqual(prev_resp.status, 200)
        self.assertGreater(len(await prev_resp.read()), 100)

        trav_resp = await self.client.get(
            f"/api/thumbnails/preview?thumbnail_id={urllib.parse.quote('out:../channels.json', safe='')}"
        )
        self.assertEqual(trav_resp.status, 404)

        # 3. Publish using post image -> contained 9:16 (1080x1920) JPEG sent to uploader & survives retry
        pub_resp = await self.client.post(
            "/api/publish",
            json={
                "source_type": "output",
                "source_id": "threads-thumb-demo/clip.mp4",
                "channel_uids": [self.yt_ch.uid, self.tt_ch.uid],
                "title": "Contain Thumb Demo",
                "visibility": "PUBLIC",
                "thumbnail_id": thumb_id,
                "dry_run": True,
            },
        )
        self.assertEqual(pub_resp.status, 202)
        job_id = (await pub_resp.json())["job"]["id"]

        for _ in range(30):
            await asyncio.sleep(0.05)
            r = await self.client.get(f"/api/jobs/{job_id}")
            job_data = (await r.json())["job"]
            if job_data["status"] in ("completed", "partial", "failed"):
                break

        self.assertEqual(job_data["status"], "partial")
        self.assertIsNotNone(self._last_thumbnail_path)
        self.assertLess(Path(self._last_thumbnail_path).stat().st_size, 2 * 1024 * 1024)
        with Image.open(self._last_thumbnail_path) as padded_im:
            self.assertEqual(padded_im.size, (1080, 1920))

        # 4. Simulate restart cleared paths & retry failed TikTok channel -> thumbnail path resolves again
        self.job_manager._jobs[job_id].video_path = ""
        self.job_manager._jobs[job_id].thumbnail_path = None
        self._last_thumbnail_path = None
        retry_resp = await self.client.post(f"/api/jobs/{job_id}/retry")
        self.assertEqual(retry_resp.status, 202)
        retry_id = (await retry_resp.json())["job"]["id"]

        for _ in range(30):
            await asyncio.sleep(0.05)
            r = await self.client.get(f"/api/jobs/{retry_id}")
            if (await r.json())["job"]["status"] == "completed":
                break

        self.assertIsNotNone(self._last_thumbnail_path)
        with Image.open(self._last_thumbnail_path) as retry_im:
            self.assertEqual(retry_im.size, (1080, 1920))


class TestPublisherThumbnailNote(unittest.TestCase):
    def test_youtube_thumbnail_note_surfaces_in_channel_detail_and_log(self) -> None:
        from unittest.mock import patch
        from threadstudio.services.publisher import PublishRequest, publish_to_channels

        class _DummyProvider:
            def run_in_session(self, _profile_id, task, **_kwargs):
                return task(None)

        class _DummyPostConfig:
            def __init__(self, **_kwargs):
                pass

        def _fake_multi(_ctx, _cfg):
            return {
                "youtube": {
                    "ok": True,
                    "result": {
                        "video_link": "https://youtube.com/shorts/demo123",
                        "visibility": "PRIVATE",
                        "thumbnail_applied": False,
                        "thumbnail_note": "Kênh chưa xác minh SĐT để bật Custom Thumbnail",
                    },
                },
                "tiktok": {
                    "ok": True,
                    "result": {"visibility": "ONLY_YOU"},
                },
            }

        yt_ch = SocialChannel(
            platform="youtube",
            account_id="UC_NOTE",
            display_name="Prompt Box",
            profile_id="prof-1",
            provider_id="camoufox",
        )
        tt_ch = SocialChannel(
            platform="tiktok",
            account_id="tt_note",
            display_name="TT Channel",
            profile_id="prof-1",
            provider_id="camoufox",
        )
        logs: list[str] = []
        req = PublishRequest(video_path="clip.mp4", title="Demo", visibility="PRIVATE")

        with (
            patch("threadstudio.services.publisher.get_provider", return_value=_DummyProvider()),
            patch("threadstudio.services.publisher._import_multi_uploader", return_value=(_DummyPostConfig, _fake_multi)),
        ):
            results = publish_to_channels([yt_ch, tt_ch], req, on_log=logs.append)

        by_plat = {r.channel.platform: r for r in results}
        self.assertTrue(by_plat["youtube"].ok)
        self.assertIn("⚠ Kênh chưa xác minh SĐT để bật Custom Thumbnail", by_plat["youtube"].detail)
        self.assertTrue(by_plat["tiktok"].ok)
        self.assertEqual(by_plat["tiktok"].detail, "Thành công (ONLY_YOU)")
        self.assertTrue(any("Prompt Box" in line and "xác minh SĐT" in line for line in logs))


class TestProxyNormalizationAndMasking(unittest.TestCase):
    def test_mmo_four_part_and_url_proxy_formats(self) -> None:
        from threadstudio.services.camoufox_provider import (
            mask_proxy_label,
            normalize_proxy_string,
            parse_proxy_url,
        )

        # 4-part MMO proxy format: host:port:user:pass
        parsed = parse_proxy_url("103.10.20.30:8080:acc01:s3cr3tPass")
        self.assertEqual(
            parsed,
            {
                "server": "http://103.10.20.30:8080",
                "username": "acc01",
                "password": "s3cr3tPass",
            },
        )
        masked = mask_proxy_label("103.10.20.30:8080:acc01:s3cr3tPass")
        self.assertEqual(masked, "http://acc01:••••@103.10.20.30:8080")
        self.assertNotIn("s3cr3tPass", masked)

        # Standard socks5 URL format
        norm_socks = normalize_proxy_string("socks5://myuser:pw123@1.2.3.4:1080")
        self.assertEqual(norm_socks, "socks5://myuser:pw123@1.2.3.4:1080")
        self.assertEqual(mask_proxy_label(norm_socks), "socks5://myuser:••••@1.2.3.4:1080")

        # Direct / empty
        self.assertIsNone(parse_proxy_url(""))
        self.assertEqual(mask_proxy_label("direct"), "Direct")

        # Invalid proxy raises ValueError
        with self.assertRaises(ValueError):
            parse_proxy_url("not-a-valid-proxy")

    def test_camoufox_provider_force_headed_restart_and_update(self):
        from unittest.mock import patch
        from threadstudio.services import camoufox_provider as cp

        created_actors = []

        class _StubActor:
            def __init__(
                self,
                profile_id,
                user_data_dir,
                *,
                headless=False,
                proxy_cfg=None,
                os_name="macos",
                fingerprint=None,
                persona=None,
            ):
                self.profile_id = profile_id
                self.user_data_dir = user_data_dir
                self.headless = headless
                self.proxy_cfg = proxy_cfg
                self.os_name = os_name
                self.fingerprint = fingerprint
                self.persona = persona
                self.alive = False
                self.stop_calls = 0
                self.submitted = 0
                created_actors.append(self)

            def start(self, timeout=45.0):
                self.alive = True

            def is_alive(self):
                return self.alive

            def stop(self, timeout=15.0):
                self.stop_calls += 1
                self.alive = False

            def submit(self, fn, timeout=None):
                self.submitted += 1
                return fn(None)

        with tempfile.TemporaryDirectory() as tmpdir, patch.object(cp, "_CamoufoxActor", _StubActor):
            prov = cp.CamoufoxProvider(profiles_root=Path(tmpdir))
            prof = prov.create_profile("demo", proxy="1.2.3.4:8080:u:p", os_name="macos")

            # Update while stopped works and preserves/updates fields
            updated = prov.update_profile(prof.id, name="demo-2", os_name="linux")
            self.assertEqual(updated.name, "demo-2")
            self.assertEqual(updated.os_name, "linux")
            self.assertEqual(updated.proxy_label, "http://u:••••@1.2.3.4:8080")

            # Start headless
            prov.start_profile(prof.id, headless=True)
            self.assertEqual(len(created_actors), 1)
            self.assertTrue(prov.is_running_headless(prof.id))

            # Update while running is blocked
            with self.assertRaises(RuntimeError):
                prov.update_profile(prof.id, name="blocked")

            # Requesting headless=False restarts headless actor into headed actor
            prov.start_profile(prof.id, headless=False)
            self.assertEqual(created_actors[0].stop_calls, 1)
            self.assertEqual(len(created_actors), 2)
            self.assertFalse(created_actors[1].headless)
            self.assertFalse(prov.is_running_headless(prof.id))

            # Requesting headless=False again reuses headed actor (no extra stop/start)
            prov.start_profile(prof.id, headless=False)
            self.assertEqual(len(created_actors), 2)
            self.assertEqual(created_actors[1].stop_calls, 0)

            # Background run_in_session with headless=None does NOT downgrade headed -> headless
            res = prov.run_in_session(prof.id, lambda _ctx: "ok", auto_start=True, headless=None)
            self.assertEqual(res, "ok")
            self.assertEqual(len(created_actors), 2)
            self.assertFalse(prov.is_running_headless(prof.id))


class TestWebAccountsAndProfilesAPI(AioHTTPTestCase):
    async def get_application(self):
        import os
        from threadstudio.services.browser_provider import BrowserProfile, resolve_browser_headless
        from threadstudio.services.camoufox_provider import mask_proxy_label, normalize_proxy_string
        from threadstudio.services.channel_store import now_iso
        from threadstudio.services.donut_client import DonutPlanRequiredError
        from threadstudio.web.account_manager import AccountManager

        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self._old_bh = os.environ.get("BROWSER_HEADLESS")
        os.environ["BROWSER_HEADLESS"] = "true"

        self.settings_file = root / "settings.json"
        self.settings = AppSettings(
            output_root=str(root / "output"),
            browser_provider="camoufox",
            donut_api_host="http://127.0.0.1:10108",
        )

        self.channel_store = ChannelStore(path=root / "channels.json")
        # Seed an existing channel currently on 24h quota cooldown
        self.existing_yt = SocialChannel(
            platform="youtube",
            account_id="UC_QUOTA_KEEP",
            display_name="Old Name",
            profile_id="cam-1",
            provider_id="camoufox",
            handle="@keepquota",
            extra={"quota_exhausted_at": now_iso()},
        )
        self.channel_store.upsert(self.existing_yt)

        class _FakePage:
            def __init__(self, log_list: list[str]) -> None:
                self._logs = log_list

            def goto(self, url: str, **_kwargs) -> None:
                self._logs.append(url)

        class _FakeContext:
            def __init__(self, log_list: list[str]) -> None:
                self.pages = [_FakePage(log_list)]

            def new_page(self):
                return self.pages[0]

        class _FakeCamoufoxProvider:
            provider_id = "camoufox"
            display_name = "Camoufox (Playwright Native)"
            supports_profile_crud = True

            def __init__(self) -> None:
                self.start_calls: list[tuple[str, bool]] = []
                self.visited_urls: list[str] = []
                self.kill_all_called = False
                self._running_headless: dict[str, bool] = {}
                self._profiles: dict[str, BrowserProfile] = {
                    "cam-1": BrowserProfile(
                        id="cam-1",
                        name="Alpha Cam",
                        provider_id="camoufox",
                        is_running=False,
                        proxy_label="Direct",
                        os_name="macos",
                    )
                }

            def list_profiles(self) -> list[BrowserProfile]:
                return sorted(self._profiles.values(), key=lambda p: p.name.lower())

            def create_profile(self, name: str, *, proxy: str = "", os_name: str = "macos") -> BrowserProfile:
                norm_proxy = normalize_proxy_string(proxy) if proxy.strip() else ""
                pid = f"cam-{len(self._profiles) + 1}"
                prof = BrowserProfile(
                    id=pid,
                    name=name.strip(),
                    provider_id="camoufox",
                    is_running=False,
                    proxy_label=mask_proxy_label(norm_proxy),
                    os_name=os_name,
                )
                self._profiles[pid] = prof
                return prof

            def delete_profile(self, profile_id: str) -> None:
                prof = self._profiles.get(profile_id)
                if prof and prof.is_running:
                    raise RuntimeError("Hãy Kill profile trước khi xóa.")
                self._profiles.pop(profile_id, None)

            def update_profile(
                self,
                profile_id: str,
                *,
                name: str | None = None,
                proxy: str | None = None,
                os_name: str | None = None,
            ) -> BrowserProfile:
                prof = self._profiles.get(profile_id)
                if not prof:
                    raise KeyError(profile_id)
                if prof.is_running:
                    raise RuntimeError("Hãy Kill profile trước khi chỉnh sửa.")
                if name is not None:
                    clean_name = name.strip()
                    if not clean_name:
                        raise ValueError("Tên profile không được để trống.")
                    prof.name = clean_name
                if proxy is not None:
                    norm_proxy = normalize_proxy_string(proxy) if proxy.strip() else ""
                    prof.proxy_label = mask_proxy_label(norm_proxy)
                if os_name is not None:
                    prof.os_name = os_name if os_name in ("macos", "windows", "linux") else "macos"
                return prof

            def is_running_headless(self, profile_id: str) -> bool | None:
                prof = self._profiles.get(profile_id)
                if not prof or not prof.is_running:
                    return None
                return self._running_headless.get(profile_id, False)

            def start_profile(self, profile_id: str, *, headless: bool | None = None) -> None:
                if profile_id not in self._profiles:
                    raise KeyError(profile_id)
                resolved = resolve_browser_headless(default=False) if headless is None else headless
                prof = self._profiles[profile_id]
                if prof.is_running:
                    cur = self._running_headless.get(profile_id, False)
                    if headless is False and cur:
                        self.kill_profile(profile_id)
                    else:
                        return
                self.start_calls.append((profile_id, resolved))
                prof.is_running = True
                self._running_headless[profile_id] = resolved

            def kill_profile(self, profile_id: str) -> None:
                if profile_id in self._profiles:
                    self._profiles[profile_id].is_running = False
                self._running_headless.pop(profile_id, None)

            def kill_all(self) -> None:
                self.kill_all_called = True
                self._running_headless.clear()
                for p in self._profiles.values():
                    p.is_running = False

            def run_in_session(self, profile_id: str, task, *, auto_start: bool = True, headless: bool | None = None):
                if auto_start and not self._profiles[profile_id].is_running:
                    self.start_profile(profile_id, headless=headless)
                return task(_FakeContext(self.visited_urls))

        class _FakeDonutProvider:
            provider_id = "donut"
            display_name = "Donut Browser (CDP)"
            supports_profile_crud = False

            def list_profiles(self) -> list[BrowserProfile]:
                return [
                    BrowserProfile(
                        id="donut-free-1",
                        name="Donut Free Profile",
                        provider_id="donut",
                        is_running=False,
                        proxy_label="socks5://9.9.9.9:1080",
                        os_name="windows",
                    )
                ]

            def start_profile(self, profile_id: str, *, headless: bool | None = None) -> None:
                raise DonutPlanRequiredError(f"Gói Free không hỗ trợ bật {profile_id} qua API (402).")

            def kill_profile(self, profile_id: str) -> None:
                raise DonutPlanRequiredError("HTTP 402")

            def run_in_session(self, profile_id: str, task, **_kwargs):
                return task(_FakeContext([]))

        self.fake_cam = _FakeCamoufoxProvider()
        self.fake_donut = _FakeDonutProvider()

        def fake_scan(_prov, prof: BrowserProfile, platforms: tuple[str, ...]):
            found: list[SocialChannel] = []
            if "youtube" in platforms and prof.id == "cam-1":
                found.append(
                    SocialChannel(
                        platform="youtube",
                        account_id="UC_QUOTA_KEEP",
                        display_name="Updated Alpha YT",
                        handle="@keepquota",
                        avatar_url="https://example.com/a.jpg",
                        profile_id=prof.id,
                        provider_id=prof.provider_id,
                        extra={"subscribers": "15.2K subscribers", "channel_url": "https://youtube.com/channel/UC_QUOTA_KEEP"},
                    )
                )
            if "tiktok" in platforms:
                found.append(
                    SocialChannel(
                        platform="tiktok",
                        account_id=f"tt_{prof.id}",
                        display_name=f"TikTok {prof.name}",
                        handle=f"@tt_{prof.id}",
                        profile_id=prof.id,
                        provider_id=prof.provider_id,
                        extra={"followers_count": "42K", "likes_count": "210K"},
                    )
                )
            return found, []

        self.job_manager = JobManager(store_path=root / "web_jobs.json", max_concurrent_jobs=1)
        self.acct_manager = AccountManager(
            self.settings,
            settings_path=self.settings_file,
            providers_map={"camoufox": self.fake_cam, "donut": self.fake_donut},
            scan_profile_fn=fake_scan,
        )

        dist_dir = root / "dist"
        dist_dir.mkdir(parents=True, exist_ok=True)
        (dist_dir / "index.html").write_text("<html><body>Portal</body></html>", encoding="utf-8")

        return create_app(
            settings=self.settings,
            channel_store=self.channel_store,
            upload_store=UploadStore(
                upload_dir=root / "uploads",
                output_dir=root / "output",
                thumbnail_dir=root / "thumbs",
            ),
            job_manager=self.job_manager,
            generation_manager=GenerationManager(self.settings, emit_event=self.job_manager.emit_event),
            account_manager=self.acct_manager,
            dist_dir=dist_dir,
            register_default_providers=False,
        )

    async def tearDownAsync(self) -> None:
        import os

        if self._old_bh is None:
            os.environ.pop("BROWSER_HEADLESS", None)
        else:
            os.environ["BROWSER_HEADLESS"] = self._old_bh
        self._tmp.cleanup()

    async def test_profiles_crud_env_headless_donut_402_and_scan_preserves_quota(self) -> None:
        import os

        # 1. Settings endpoint reflects .env BROWSER_HEADLESS=true
        s_resp = await self.client.get("/api/accounts/settings")
        self.assertEqual(s_resp.status, 200)
        s_data = await s_resp.json()
        self.assertEqual(s_data["browser_provider"], "camoufox")
        self.assertTrue(s_data["browser_headless"])

        # 2. Create Camoufox profile with MMO proxy -> password masked in API response
        c_resp = await self.client.post(
            "/api/profiles",
            json={
                "name": "Beta Cam",
                "proxy": "103.55.66.77:8080:myuser:TopSecret99",
                "os_name": "windows",
            },
        )
        self.assertEqual(c_resp.status, 201)
        prof_beta = (await c_resp.json())["profile"]
        self.assertEqual(prof_beta["proxy_label"], "http://myuser:••••@103.55.66.77:8080")
        self.assertNotIn("TopSecret99", prof_beta["proxy_label"])
        self.assertTrue(prof_beta["has_proxy"])

        # 3. Normal Start respects BROWSER_HEADLESS=true from env
        start1 = await self.client.post(
            f"/api/profiles/{prof_beta['id']}/start",
            json={},
        )
        self.assertEqual(start1.status, 200)
        start1_data = await start1.json()
        self.assertTrue(start1_data["browser_headless"])
        self.assertFalse(start1_data["restarted_headed"])
        self.assertEqual(self.fake_cam.start_calls[-1], (prof_beta["id"], True))

        # Quick Open popup passes headless=False -> restarts headless profile into headed mode
        start_headed = await self.client.post(
            f"/api/profiles/{prof_beta['id']}/start",
            json={"open_url": "https://studio.youtube.com", "headless": False},
        )
        self.assertEqual(start_headed.status, 200)
        start_headed_data = await start_headed.json()
        self.assertFalse(start_headed_data["browser_headless"])
        self.assertTrue(start_headed_data["restarted_headed"])
        self.assertEqual(self.fake_cam.start_calls[-1], (prof_beta["id"], False))
        self.assertIn("https://studio.youtube.com", self.fake_cam.visited_urls)

        # Quick Open again while already headed -> reuses headed session without restarting
        start_headed_again = await self.client.post(
            f"/api/profiles/{prof_beta['id']}/start",
            json={"open_url": "https://www.tiktok.com/tiktokstudio", "headless": False},
        )
        self.assertEqual(start_headed_again.status, 200)
        again_data = await start_headed_again.json()
        self.assertFalse(again_data["browser_headless"])
        self.assertFalse(again_data["restarted_headed"])
        self.assertIn("https://www.tiktok.com/tiktokstudio", self.fake_cam.visited_urls)

        # Unsafe URL scheme rejected
        bad_url = await self.client.post(
            f"/api/profiles/{prof_beta['id']}/start",
            json={"open_url": "javascript:alert(1)"},
        )
        self.assertEqual(bad_url.status, 400)

        # Even while BROWSER_HEADLESS=true, Threads login ALWAYS forces headed mode
        th_resp = await self.client.post("/api/profiles/threads-login")
        self.assertEqual(th_resp.status, 200)
        th_data = await th_resp.json()
        self.assertFalse(th_data["browser_headless"])
        self.assertFalse(th_data["restarted_headed"])
        self.assertEqual(th_data["profile"]["name"], "threads")
        self.assertTrue(th_data["profile"]["is_threads_profile"])
        self.assertEqual(self.fake_cam.start_calls[-1][1], False)
        self.assertIn("https://www.threads.com/login", self.fake_cam.visited_urls)

        # 4. Cannot delete running profile until killed; delete with delete_channels=1 removes linked channels
        man_ch_resp = await self.client.post(
            "/api/channels",
            json={
                "platform": "tiktok",
                "provider_id": "camoufox",
                "profile_id": prof_beta["id"],
                "account_id": "beta_creator",
                "display_name": "Beta Creator",
                "handle": "beta_creator",
            },
        )
        self.assertEqual(man_ch_resp.status, 201)
        self.assertEqual((await man_ch_resp.json())["channel"]["handle"], "@beta_creator")

        del_running = await self.client.delete(f"/api/profiles/{prof_beta['id']}")
        self.assertEqual(del_running.status, 400)

        edit_running = await self.client.patch(
            f"/api/profiles/{prof_beta['id']}",
            json={"name": "Beta Running"},
        )
        self.assertEqual(edit_running.status, 400)

        kill_resp = await self.client.post(f"/api/profiles/{prof_beta['id']}/kill")
        self.assertEqual(kill_resp.status, 200)

        # Edit profile name & os_name without proxy -> preserves existing proxy
        edit_keep_proxy = await self.client.patch(
            f"/api/profiles/{prof_beta['id']}",
            json={"name": "Beta Edited", "os_name": "linux"},
        )
        self.assertEqual(edit_keep_proxy.status, 200)
        edited_prof = (await edit_keep_proxy.json())["profile"]
        self.assertEqual(edited_prof["name"], "Beta Edited")
        self.assertEqual(edited_prof["os_name"], "linux")
        self.assertEqual(edited_prof["proxy_label"], "http://myuser:••••@103.55.66.77:8080")
        self.assertTrue(edited_prof["has_proxy"])

        # Edit proxy -> masks new password; clear proxy -> Direct
        edit_new_proxy = await self.client.patch(
            f"/api/profiles/{prof_beta['id']}",
            json={"proxy": "10.0.0.2:9090:newuser:NewSecret1"},
        )
        self.assertEqual(edit_new_proxy.status, 200)
        self.assertEqual(
            (await edit_new_proxy.json())["profile"]["proxy_label"],
            "http://newuser:••••@10.0.0.2:9090",
        )

        edit_clear_proxy = await self.client.patch(
            f"/api/profiles/{prof_beta['id']}",
            json={"proxy": ""},
        )
        self.assertEqual(edit_clear_proxy.status, 200)
        cleared_prof = (await edit_clear_proxy.json())["profile"]
        self.assertEqual(cleared_prof["proxy_label"], "Direct")
        self.assertFalse(cleared_prof["has_proxy"])

        del_ok = await self.client.delete(f"/api/profiles/{prof_beta['id']}?delete_channels=1")
        self.assertEqual(del_ok.status, 200)
        self.assertEqual((await del_ok.json())["removed_channels"], 1)

        # 4b. Channel settings PATCH (custom_hashtags, posting_schedule, topic_description) + validation
        bad_sched = await self.client.patch(
            "/api/channels/youtube:UC_QUOTA_KEEP",
            json={"posting_schedule": ["25:99"]},
        )
        self.assertEqual(bad_sched.status, 400)

        ch_patch = await self.client.patch(
            "/api/channels/youtube:UC_QUOTA_KEEP",
            json={
                "custom_hashtags": ["#TamSu", "tamsu", "podcast"],
                "posting_schedule": ["18:30", "2", "03:00", "2:00"],
                "topic_description": "Kênh chia sẻ tâm sự đêm khuya",
            },
        )
        self.assertEqual(ch_patch.status, 200)
        patched_ch = (await ch_patch.json())["channel"]
        self.assertEqual(patched_ch["custom_hashtags"], ["TamSu", "podcast"])
        self.assertEqual(patched_ch["posting_schedule"], ["02:00", "03:00", "18:30"])
        self.assertEqual(patched_ch["topic_description"], "Kênh chia sẻ tâm sự đêm khuya")

        # Studio default hashtags via PUT /api/settings
        put_studio = await self.client.put(
            "/api/settings",
            json={"publishing": {"default_hashtags": ["#Shorts", "shorts", "viral"]}},
        )
        self.assertEqual(put_studio.status, 200)
        studio_data = await put_studio.json()
        self.assertEqual(studio_data["publishing"]["default_hashtags"], ["Shorts", "viral"])

        # 5. Concurrent channel scan updates channels AND preserves quota + user channel settings!
        scan_resp = await self.client.post(
            "/api/channels/scan",
            json={
                "provider_id": "camoufox",
                "profile_ids": ["cam-1"],
                "platforms": ["youtube", "tiktok"],
                "concurrency": 2,
            },
        )
        self.assertEqual(scan_resp.status, 202)

        for _ in range(30):
            await asyncio.sleep(0.05)
            st = (await (await self.client.get("/api/channels/scan")).json())["scan"]
            if not st["scanning"]:
                break

        self.assertEqual(st["completed_profiles"], 1)
        self.assertEqual(st["found_count"], 2)

        ch_list = (await (await self.client.get("/api/channels")).json())["channels"]
        by_uid = {c["uid"]: c for c in ch_list}
        self.assertEqual(by_uid["youtube:UC_QUOTA_KEEP"]["display_name"], "Updated Alpha YT")
        self.assertEqual(by_uid["youtube:UC_QUOTA_KEEP"]["extra"]["subscribers"], "15.2K subscribers")
        # Crucial regression check: quota_exhausted & channel settings must survive re-scan!
        self.assertTrue(by_uid["youtube:UC_QUOTA_KEEP"]["quota_exhausted"])
        self.assertEqual(by_uid["youtube:UC_QUOTA_KEEP"]["custom_hashtags"], ["TamSu", "podcast"])
        self.assertEqual(by_uid["youtube:UC_QUOTA_KEEP"]["posting_schedule"], ["02:00", "03:00", "18:30"])
        self.assertEqual(
            by_uid["youtube:UC_QUOTA_KEEP"]["topic_description"],
            "Kênh chia sẻ tâm sự đêm khuya",
        )
        self.assertIn("tiktok:tt_cam-1", by_uid)

        # Clear 24h quota manually via endpoint
        clr_resp = await self.client.post("/api/channels/youtube:UC_QUOTA_KEEP/clear-quota")
        self.assertEqual(clr_resp.status, 200)
        self.assertFalse((await clr_resp.json())["channel"]["quota_exhausted"])

        # Bulk delete
        bulk_resp = await self.client.post(
            "/api/channels/bulk-delete",
            json={"uids": ["tiktok:tt_cam-1"]},
        )
        self.assertEqual(bulk_resp.status, 200)
        self.assertEqual((await bulk_resp.json())["removed"], 1)

        # 6. Switch to Donut Browser, save masked API key, and verify HTTP 402 DonutPlanRequiredError
        put_donut = await self.client.put(
            "/api/accounts/settings",
            json={
                "browser_provider": "donut",
                "donut_api_host": "http://127.0.0.1:10108",
                "donut_api_key": "donut_bearer_secret_xyz9",
            },
        )
        self.assertEqual(put_donut.status, 200)
        put_data = await put_donut.json()
        self.assertEqual(put_data["settings"]["browser_provider"], "donut")
        self.assertTrue(put_data["settings"]["has_donut_api_key"])
        self.assertEqual(put_data["settings"]["donut_api_key_masked"], "••••xyz9")
        self.assertEqual(len(put_data["profiles_snapshot"]["profiles"]), 1)
        # Cross-provider cache still remembers Camoufox profile name 'Alpha Cam'!
        self.assertIn("camoufox:cam-1", put_data["profiles_snapshot"]["all_profile_names"])

        donut_start = await self.client.post("/api/profiles/donut-free-1/start")
        self.assertEqual(donut_start.status, 402)
        donut_err = await donut_start.json()
        self.assertEqual(donut_err["error_code"], "donut_plan_required")


class TestRootOrderingAndNormalizerLayers(unittest.TestCase):
    def test_scraper_resolves_true_root_post_first_and_excludes_related_threads(self) -> None:
        from threadstudio.scrapers.threads_scraper import _select_comments, resolve_root_and_replies

        # Simulate bug scenario: XHR arrives first with a low-like comment, while SSR contains
        # `containing_thread` [root_post, target_reply] plus an unrelated viral post in `related_threads`.
        xhr_early_comment = {
            "data": {
                "reply_threads": [
                    {
                        "thread_items": [
                            {
                                "post": {
                                    "pk": "pk_cmt_early",
                                    "code": "CMT_EARLY",
                                    "user": {"username": "vanvo201"},
                                    "caption": {"text": "Vùng cầu Thuận Phước năng lượng rất xấu"},
                                    "like_count": 8,
                                    "text_post_app_info": {
                                        "is_reply": True,
                                        "reply_to_author": {"username": "tibi.reviewhomestay"},
                                    },
                                }
                            },
                            {
                                "post": {
                                    "pk": "pk_cmt_2",
                                    "code": "CMT_2",
                                    "user": {"username": "matrot.blend"},
                                    "caption": {"text": "Đà Nẵng được trấn bằng tứ linh Long Lân Quy Phụng"},
                                    "like_count": 207,
                                    "text_post_app_info": {
                                        "is_reply": True,
                                        "reply_to_author": {"username": "tibi.reviewhomestay"},
                                    },
                                }
                            },
                        ]
                    }
                ]
            }
        }

        ssr_main_and_related = {
            "data": {
                "containing_thread": {
                    "thread_items": [
                        {
                            "post": {
                                "pk": "pk_true_root",
                                "code": "ROOT_DN",
                                "user": {"username": "tibi.reviewhomestay"},
                                "caption": {"text": "Ở Đà Nẵng có truyền thuyết đô thị nào không mọi người ơi?"},
                                "like_count": 502,
                                "text_post_app_info": {
                                    "is_reply": False,
                                    "reply_to_author": None,
                                    "direct_reply_count": 77,
                                },
                            }
                        },
                        {
                            "post": {
                                "pk": "pk_cmt_early",
                                "code": "CMT_EARLY",
                                "user": {"username": "vanvo201"},
                                "caption": {"text": "Vùng cầu Thuận Phước năng lượng rất xấu"},
                                "like_count": 8,
                                "text_post_app_info": {
                                    "is_reply": True,
                                    "reply_to_author": {"username": "tibi.reviewhomestay"},
                                },
                            }
                        },
                    ]
                },
                "related_threads": [
                    {
                        "thread_items": [
                            {
                                "post": {
                                    "pk": "pk_unrelated_viral",
                                    "code": "UNRELATED_999",
                                    "user": {"username": "tiemsicame_2nd"},
                                    "caption": {"text": "Bài viết liên quan 1007 tim không thuộc thread này"},
                                    "like_count": 1007,
                                    "text_post_app_info": {"is_reply": False, "reply_to_author": None},
                                }
                            }
                        ]
                    }
                ],
                "other_feed_post": {
                    "post": {
                        "pk": "pk_standalone_other",
                        "code": "OTHER_111",
                        "user": {"username": "stranger_root"},
                        "caption": {"text": "Một bài gốc độc lập khác bị lọt vào JSON"},
                        "like_count": 900,
                        "text_post_app_info": {"is_reply": False, "reply_to_author": None},
                    }
                },
            }
        }

        # Even if the user shared a link pointing to the comment `CMT_EARLY`, root must be `tibi.reviewhomestay`!
        root, replies = resolve_root_and_replies(
            [ssr_main_and_related],
            [xhr_early_comment],
            final_url="https://www.threads.com/@vanvo201/post/CMT_EARLY",
            original_url="https://www.threads.com/share/_tFLVoPdj",
        )
        self.assertEqual(root["username"], "tibi.reviewhomestay")
        self.assertEqual(root["code"], "ROOT_DN")

        selected = _select_comments(root, replies, comment_mode="top_likes_no_author", max_comments=8)
        usernames = [c["username"] for c in selected]
        self.assertEqual(usernames, ["matrot.blend", "vanvo201"])
        self.assertNotIn("tiemsicame_2nd", usernames)
        self.assertNotIn("stranger_root", usernames)
        self.assertNotIn("tibi.reviewhomestay", usernames)

    def test_video_job_enabled_segments_always_puts_root_first(self) -> None:
        job = VideoJob(
            segments=[
                SegmentItem(seg_id="cmt_01", is_root_post=False, username="c1", raw_text="Comment 1", spoken_text="Comment 1"),
                SegmentItem(seg_id="root", is_root_post=True, username="author", raw_text="Post gốc", spoken_text="Post gốc"),
                SegmentItem(seg_id="cmt_02", is_root_post=False, username="c2", raw_text="Comment 2", spoken_text="Comment 2"),
            ]
        )
        ordered = job.enabled_segments
        self.assertEqual([s.seg_id for s in ordered], ["root", "cmt_01", "cmt_02"])
        self.assertTrue(ordered[0].is_root_post)

    def test_normalizer_independent_offline_and_ai_flags(self) -> None:
        from unittest.mock import patch
        from threadstudio.ai.text_normalizer import normalize_segments_batch

        # 1. Both disabled -> keeps abbreviations untouched, only strips raw URLs
        s_none = [SegmentItem(seg_id="root", is_root_post=True, username="u", raw_text="mình ko tìm đc https://x.com")]
        events_none: list[tuple[str, str, str]] = []
        normalize_segments_batch(
            s_none,
            use_offline=False,
            use_ai=False,
            on_step_event=lambda k, st, d: events_none.append((k, st, d)),
        )
        self.assertEqual(s_none[0].spoken_text, "mình ko tìm đc")
        self.assertIn(("offline_norm", "skipped", "Đã tắt"), events_none)
        self.assertIn(("ai_norm", "skipped", "Đã tắt"), events_none)

        # 2. Offline only -> expands teencode deterministically without calling Gemini
        s_off = [SegmentItem(seg_id="root", is_root_post=True, username="u", raw_text="mình ko tìm đc")]
        normalize_segments_batch(s_off, gemini_api_key="fake_key", use_offline=True, use_ai=False)
        self.assertEqual(s_off[0].spoken_text, "mình không tìm được.")

        # 3. AI only -> skips offline dictionary and uses Gemini JSON output
        s_ai = [SegmentItem(seg_id="root", is_root_post=True, username="u", raw_text="mình ko tìm đc")]
        with patch(
            "threadstudio.ai.text_normalizer.generate_gemini_json",
            return_value={"root": "Mình chẳng tìm được câu nào cả."},
        ):
            normalize_segments_batch(s_ai, gemini_api_key="fake_key", use_offline=False, use_ai=True)
        self.assertEqual(s_ai[0].spoken_text, "Mình chẳng tìm được câu nào cả.")

        # 4. AI error -> falls back cleanly AND emits 'warning' status (never misleading 'done' green check)
        s_warn = [SegmentItem(seg_id="root", is_root_post=True, username="u", raw_text="mình ko tìm đc")]
        warn_events: list[tuple[str, str, str]] = []
        with patch(
            "threadstudio.ai.text_normalizer.generate_gemini_json",
            side_effect=RuntimeError("HTTP 503 Service Unavailable"),
        ):
            normalize_segments_batch(
                s_warn,
                gemini_api_key="fake_key",
                use_offline=True,
                use_ai=True,
                on_step_event=lambda k, st, d: warn_events.append((k, st, d)),
            )
        self.assertEqual(s_warn[0].spoken_text, "mình không tìm được.")
        ai_statuses = [st for k, st, _ in warn_events if k == "ai_norm"]
        self.assertIn("warning", ai_statuses)
        self.assertNotIn("done", ai_statuses)


class TestGenerationPipelineMetadataAndStepsAPI(AioHTTPTestCase):
    async def get_application(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.output_dir = root / "output"
        self.upload_store = UploadStore(
            upload_dir=root / "web_uploads",
            output_dir=self.output_dir,
            thumbnail_dir=root / "web_thumbnails",
        )
        self.channel_store = ChannelStore(path=root / "channels.json")
        self.job_manager = JobManager(store_path=root / "web_jobs.json", max_concurrent_jobs=1)
        self.settings = AppSettings(
            output_root=str(self.output_dir),
            gemini_api_key="test-gemini-key-123",
            gemini_model="gemini-2.5-flash",
        )
        self.gen_manager = GenerationManager(self.settings, emit_event=self.job_manager.emit_event)
        dist_dir = root / "dist"
        dist_dir.mkdir(parents=True, exist_ok=True)
        (dist_dir / "index.html").write_text("<html>Portal</html>", encoding="utf-8")

        return create_app(
            settings=self.settings,
            channel_store=self.channel_store,
            upload_store=self.upload_store,
            job_manager=self.job_manager,
            generation_manager=self.gen_manager,
            dist_dir=dist_dir,
            register_default_providers=False,
        )

    async def tearDownAsync(self) -> None:
        await super().tearDownAsync()
        self._tmp.cleanup()

    async def test_auto_pipeline_steps_high_ctr_sidecar_and_on_demand_regenerate(self) -> None:
        import json
        from unittest.mock import patch

        # Health endpoint exposes ai_configured=True
        h_resp = await self.client.get("/api/health")
        self.assertEqual(h_resp.status, 200)
        self.assertTrue((await h_resp.json())["ai_configured"])

        # Deliberately return comment before root from fake scraper to verify pipeline enforces root-first
        def fake_scrape(_url, **_kwargs):
            on_prog = _kwargs.get("on_progress")
            if on_prog:
                on_prog("Đang mở bài Threads...", 12.0)
            return "da_nang_truyen_thuyet", [
                SegmentItem(
                    seg_id="cmt_01",
                    is_root_post=False,
                    username="commenter_top",
                    raw_text="Cầu Rồng ko bao h ngập lun",
                    spoken_text="Cầu Rồng ko bao h ngập lun",
                    likes=210,
                ),
                SegmentItem(
                    seg_id="root",
                    is_root_post=True,
                    username="author_dn",
                    raw_text="Ở Đà Nẵng có truyền thuyết đô thị nào ko mn?",
                    spoken_text="Ở Đà Nẵng có truyền thuyết đô thị nào ko mn?",
                    likes=500,
                ),
            ]

        gemini_prompts: list[str] = []

        def fake_gemini_json(parts, **_kwargs):
            txt = parts[0]["text"]
            gemini_prompts.append(txt)
            if "seg_id" in txt:
                return {
                    "root": "Ở Đà Nẵng có truyền thuyết đô thị nào không mọi người?",
                    "cmt_01": "Cầu Rồng không bao giờ ngập luôn.",
                }
            return {
                "title": "Bí ẩn truyền thuyết đô thị ở Đà Nẵng khiến dân mạng xôn xao",
                "description": "Những câu chuyện truyền miệng kỳ lạ tại Đà Nẵng. Bạn đã từng nghe câu chuyện nào chưa?",
                "keywords": ["#shorts", "threads", "danang", "truyenthuyet"],
            }

        def fake_tts(segments, audio_dir, **_kwargs):
            audio_dir.mkdir(parents=True, exist_ok=True)
            on_prog = _kwargs.get("on_progress")
            for idx, s in enumerate(segments):
                wav = audio_dir / f"{idx:02d}_{s.seg_id}.wav"
                wav.write_bytes(b"RIFFfakewav")
                s.audio_wav_path = str(wav)
                s.duration_sec = 2.0
                s.start_sec = idx * 2.2
                s.end_sec = (idx + 1) * 2.2
                if on_prog:
                    on_prog(idx + 1, len(segments))
            return 4.4

        rendered_segment_orders: list[list[str]] = []

        def fake_compose(job, out_dir, **_kwargs):
            on_prog = _kwargs.get("on_progress")
            if on_prog:
                on_prog("Đang xuất MP4 1080x1920...", 93.0)
            rendered_segment_orders.append([s.seg_id for s in job.enabled_segments])
            mp4 = out_dir / f"{job.title_slug}.mp4"
            mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 256)
            job.total_duration_sec = 4.4
            job.output_mp4 = str(mp4)
            return mp4

        with (
            patch("threadstudio.web.headless_pipeline.scrape_threads_url", side_effect=fake_scrape),
            patch("threadstudio.ai.text_normalizer.generate_gemini_json", side_effect=fake_gemini_json),
            patch("threadstudio.ai.metadata_generator.generate_gemini_json", side_effect=fake_gemini_json),
            patch("threadstudio.tts.router.TTSRouter.synthesize_segments_parallel", side_effect=fake_tts),
            patch("threadstudio.web.headless_pipeline.compose_final_video", side_effect=fake_compose),
            patch("threadstudio.web.generation_manager.ensure_ffmpeg_in_path"),
            patch("threadstudio.web.generation_manager.ensure_sample_assets"),
        ):
            gen_resp = await self.client.post(
                "/api/generate",
                json={
                    "urls": ["https://www.threads.com/@author_dn/post/DN123"],
                    "comment_mode": "top_likes_no_author",
                    "max_comments": 8,
                    "voice_speed": 1.25,
                    "hide_username": False,
                    "use_offline_normalizer": True,
                    "use_ai_normalizer": True,
                    "generate_high_ctr_metadata": True,
                    "require_review": False,
                },
            )
            self.assertEqual(gen_resp.status, 202)
            created_job = (await gen_resp.json())["jobs"][0]
            job_id = created_job["job_id"]
            # Review step is omitted when require_review=False
            step_keys = [st["key"] for st in created_job["steps"]]
            self.assertEqual(step_keys, ["scrape", "offline_norm", "ai_norm", "metadata", "tts", "render"])

            final_job = created_job
            for _ in range(50):
                await asyncio.sleep(0.05)
                jr = await self.client.get(f"/api/generate/jobs/{job_id}")
                final_job = (await jr.json())["job"]
                if final_job["stage"] in ("completed", "failed"):
                    break

            self.assertEqual(final_job["stage"], "completed", msg=final_job.get("error_message"))
            self.assertEqual(final_job["progress_pct"], 100.0)
            self.assertTrue(all(st["status"] == "done" for st in final_job["steps"]))
            self.assertGreaterEqual(len(final_job["logs"]), 5)
            # Root post MUST be rendered first before comments!
            self.assertEqual(rendered_segment_orders[0], ["root", "cmt_01"])
            self.assertEqual([s["seg_id"] for s in final_job["segments"]], ["root", "cmt_01"])

            # Verify sidecar JSON has High CTR metadata and status="pending"
            vids_resp = await self.client.get("/api/generated-videos")
            vids = (await vids_resp.json())["videos"]
            self.assertEqual(len(vids), 1)
            self.assertEqual(vids[0]["publish_status"], "pending")
            self.assertEqual(vids[0]["title"], "Bí ẩn truyền thuyết đô thị ở Đà Nẵng khiến dân mạng xôn xao")
            self.assertIn("danang", vids[0]["keywords"])
            self.assertNotIn("#shorts", vids[0]["keywords"])
            self.assertIn("shorts", vids[0]["keywords"])

            # Now test on-demand Gemini Regenerate button (`POST /api/ai/generate-metadata`) with custom prompt
            def fake_regen_gemini(parts, **_kwargs):
                txt = parts[0]["text"]
                self.assertIn("Giật tít hài hước kiểu GenZ", txt)
                self.assertIn("POST_GOC", txt)
                return {
                    "title": "Đà Nẵng hệ tâm linh: Cầu Rồng gánh còng lưng mỗi mùa mưa bão",
                    "description": "Nghe dân bản địa kể chuyện tâm linh Đà Nẵng mà cười xỉu. Còn truyền thuyết nào nữa không mấy ní?",
                    "keywords": ["shorts", "threads", "danang", "genz"],
                }

            with patch("threadstudio.ai.metadata_generator.generate_gemini_json", side_effect=fake_regen_gemini):
                regen_resp = await self.client.post(
                    "/api/ai/generate-metadata",
                    json={
                        "source_type": "output",
                        "source_id": vids[0]["video_rel_path"],
                        "title": vids[0]["title"],
                        "description": vids[0]["description"],
                        "keywords": vids[0]["keywords"],
                        "prompt": "Giật tít hài hước kiểu GenZ",
                        "platforms": ["YouTube Shorts", "TikTok"],
                    },
                )
                self.assertEqual(regen_resp.status, 200)
                regen_meta = (await regen_resp.json())["metadata"]
                self.assertEqual(
                    regen_meta["title"],
                    "Đà Nẵng hệ tâm linh: Cầu Rồng gánh còng lưng mỗi mùa mưa bão",
                )
                self.assertIn("genz", regen_meta["keywords"])

            # Sidecar JSON on disk was also updated with the regenerated High-CTR metadata
            vids_after = (await (await self.client.get("/api/generated-videos")).json())["videos"]
            self.assertEqual(
                vids_after[0]["title"],
                "Đà Nẵng hệ tâm linh: Cầu Rồng gánh còng lưng mỗi mùa mưa bão",
            )
            sidecar_file = (self.output_dir / vids[0]["video_rel_path"]).with_suffix(".json")
            sidecar_raw = json.loads(sidecar_file.read_text(encoding="utf-8"))
            self.assertEqual(sidecar_raw["publish_status"], "pending")
            self.assertIn("genz", sidecar_raw["keywords"])

    async def test_checkpoint_resume_pause_cancel_delete_batch_and_persistence(self) -> None:
        import threading
        from unittest.mock import patch
        from threadstudio.web.headless_pipeline import HeadlessPipelineManager

        scrape_calls = 0
        gemini_calls = 0
        tts_attempts = 0

        def fake_scrape(_url, **_kwargs):
            nonlocal scrape_calls
            scrape_calls += 1
            return "mng_oi_em_13", [
                SegmentItem(
                    seg_id="root",
                    is_root_post=True,
                    username="ngeuytnih",
                    raw_text="mng ơi em 13 tuổi cao m7",
                    spoken_text="mng ơi em 13 tuổi cao m7",
                ),
                SegmentItem(
                    seg_id="cmt_01",
                    is_root_post=False,
                    username="ban_tre",
                    raw_text="quá đỉnh lun em ơi",
                    spoken_text="quá đỉnh lun em ơi",
                ),
            ]

        def fake_gemini(parts, **_kwargs):
            nonlocal gemini_calls
            gemini_calls += 1
            txt = parts[0]["text"]
            if "seg_id" in txt:
                return {
                    "root": "Mọi người ơi em mười ba tuổi cao một mét bảy.",
                    "cmt_01": "Quá đỉnh luôn em ơi.",
                }
            return {
                "title": "13 tuổi đã cao 1m7 khiến hội anh chị trầm trồ",
                "description": "Chia sẻ bí quyết tăng chiều cao tuổi dậy thì.",
                "keywords": ["shorts", "threads", "chieucao"],
            }

        def flaky_tts(segments, audio_dir, **_kwargs):
            nonlocal tts_attempts
            tts_attempts += 1
            if tts_attempts == 1:
                raise RuntimeError(
                    "TTS Task failed: {'ret': '0', 'errmsg': 'success', 'data': {'tasks': [{'err_code': 40200011, 'err_msg': 'ExceededQPSQuota'}]}}"
                )
            audio_dir.mkdir(parents=True, exist_ok=True)
            for idx, s in enumerate(segments):
                wav = audio_dir / f"{idx:02d}_{s.seg_id}.wav"
                wav.write_bytes(b"RIFFfakewav")
                s.audio_wav_path = str(wav)
                s.duration_sec = 1.8
                s.start_sec = idx * 2.0
                s.end_sec = (idx + 1) * 2.0
            return 4.0

        def fake_compose(job, out_dir, **_kwargs):
            mp4 = out_dir / f"{job.title_slug}.mp4"
            mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 256)
            job.total_duration_sec = 4.0
            job.output_mp4 = str(mp4)
            return mp4

        with (
            patch("threadstudio.web.headless_pipeline.scrape_threads_url", side_effect=fake_scrape),
            patch("threadstudio.ai.text_normalizer.generate_gemini_json", side_effect=fake_gemini),
            patch("threadstudio.ai.metadata_generator.generate_gemini_json", side_effect=fake_gemini),
            patch("threadstudio.tts.router.TTSRouter.synthesize_segments_parallel", side_effect=flaky_tts),
            patch("threadstudio.web.headless_pipeline.compose_final_video", side_effect=fake_compose),
            patch("threadstudio.web.generation_manager.ensure_ffmpeg_in_path"),
            patch("threadstudio.web.generation_manager.ensure_sample_assets"),
        ):
            # 1. Submit job -> fails on first TTS attempt with sanitized QPS Quota error
            resp = await self.client.post(
                "/api/generate",
                json={"urls": ["https://www.threads.com/@ngeuytnih/post/Dfr4hdzEm9E"]},
            )
            self.assertEqual(resp.status, 202)
            jid = (await resp.json())["jobs"][0]["job_id"]

            failed_job = {}
            for _ in range(50):
                await asyncio.sleep(0.05)
                failed_job = (await (await self.client.get(f"/api/generate/jobs/{jid}")).json())["job"]
                if failed_job["stage"] in ("failed", "completed"):
                    break

            self.assertEqual(failed_job["stage"], "failed")
            self.assertIn("QPS Quota", failed_job["error_message"])
            self.assertNotIn("'ret': '0'", failed_job["error_message"])
            step_map = {st["key"]: st["status"] for st in failed_job["steps"]}
            self.assertEqual(step_map["scrape"], "done")
            self.assertEqual(step_map["offline_norm"], "done")
            self.assertEqual(step_map["ai_norm"], "done")
            self.assertEqual(step_map["metadata"], "done")
            self.assertEqual(step_map["tts"], "error")
            self.assertEqual(scrape_calls, 1)
            self.assertEqual(gemini_calls, 2)

            # 2. Resume from checkpoint (`from_scratch=False`) -> MUST skip scrape & Gemini, run only TTS + Render!
            res_resp = await self.client.post(
                f"/api/generate/jobs/{jid}/resume",
                json={"from_scratch": False},
            )
            self.assertEqual(res_resp.status, 200)

            resumed_job = {}
            for _ in range(50):
                await asyncio.sleep(0.05)
                resumed_job = (await (await self.client.get(f"/api/generate/jobs/{jid}")).json())["job"]
                if resumed_job["stage"] in ("completed", "failed"):
                    break

            self.assertEqual(resumed_job["stage"], "completed", msg=resumed_job.get("error_message"))
            self.assertEqual(scrape_calls, 1, "Checkpoint resume must NOT re-scrape!")
            self.assertEqual(gemini_calls, 2, "Checkpoint resume must NOT re-call Gemini!")
            self.assertEqual(tts_attempts, 2)

            # 3. Verify web_gen_jobs.json persistence & server restart recovery of active jobs -> paused
            store_file = self.gen_manager._pipeline.store_path
            self.assertTrue(store_file.is_file())
            import json as _json

            persisted = _json.loads(store_file.read_text(encoding="utf-8"))
            self.assertEqual(len(persisted["jobs"]), 1)
            # Simulate an active job interrupted mid-TTS when server restarted
            interrupted = dict(persisted["jobs"][0])
            interrupted["job_id"] = "job-interrupted-restart"
            interrupted["stage"] = "synthesizing"
            interrupted["steps"] = [
                {"key": "scrape", "label": "Cào bài", "status": "done", "detail": "OK"},
                {"key": "tts", "label": "TTS", "status": "running", "detail": "2/5 đoạn"},
            ]
            crash_store = Path(self._tmp.name) / "crash_gen_jobs.json"
            crash_store.write_text(_json.dumps({"version": 1, "jobs": [interrupted]}), encoding="utf-8")
            reloaded_mgr = HeadlessPipelineManager(self.settings, store_path=crash_store)
            try:
                reloaded_job = reloaded_mgr.jobs.get("job-interrupted-restart")
                self.assertIsNotNone(reloaded_job)
                self.assertEqual(reloaded_job.stage, "paused")
                self.assertEqual(reloaded_job.steps[0]["status"], "done")
                self.assertEqual(reloaded_job.steps[1]["status"], "waiting")
            finally:
                reloaded_mgr._executor.shutdown(wait=False)

            # 4. Test Pause + Batch Resume (`resume_paused`) + Cancel + Delete + Clear Finished
            gate = threading.Event()

            def gated_tts(segments, audio_dir, **_kwargs):
                should_abort = _kwargs.get("should_abort")
                for _ in range(40):
                    if should_abort and should_abort():
                        from threadstudio.tts.router import TTSAbortedError
                        raise TTSAbortedError("Đã dừng tạo giọng đọc.")
                    if gate.is_set():
                        break
                    threading.Event().wait(0.02)
                audio_dir.mkdir(parents=True, exist_ok=True)
                for idx, s in enumerate(segments):
                    wav = audio_dir / f"{idx:02d}_{s.seg_id}.wav"
                    wav.write_bytes(b"RIFFfakewav")
                    s.audio_wav_path = str(wav)
                    s.duration_sec = 1.5
                    s.start_sec = idx * 1.6
                    s.end_sec = (idx + 1) * 1.6
                return 3.2

            with patch("threadstudio.tts.router.TTSRouter.synthesize_segments_parallel", side_effect=gated_tts):
                resp2 = await self.client.post(
                    "/api/generate",
                    json={"urls": ["https://www.threads.com/@ngeuytnih/post/PAUSE_ME"]},
                )
                jid2 = (await resp2.json())["jobs"][0]["job_id"]
                await asyncio.sleep(0.08)

                pause_resp = await self.client.post(f"/api/generate/jobs/{jid2}/pause")
                self.assertEqual(pause_resp.status, 200)
                self.assertEqual((await pause_resp.json())["job"]["stage"], "paused")

                # Release gate and resume via batch action
                gate.set()
                batch_res = await self.client.post(
                    "/api/generate/jobs/batch",
                    json={"action": "resume_paused"},
                )
                self.assertEqual(batch_res.status, 200)
                self.assertEqual((await batch_res.json())["affected"], 1)

                done2 = {}
                for _ in range(50):
                    await asyncio.sleep(0.05)
                    done2 = (await (await self.client.get(f"/api/generate/jobs/{jid2}")).json())["job"]
                    if done2["stage"] in ("completed", "failed"):
                        break
                self.assertEqual(done2["stage"], "completed")

                # Submit a 3rd job, cancel it, then delete it individually
                gate.clear()
                resp3 = await self.client.post(
                    "/api/generate",
                    json={"urls": ["https://www.threads.com/@ngeuytnih/post/CANCEL_ME"]},
                )
                jid3 = (await resp3.json())["jobs"][0]["job_id"]
                cancel_resp = await self.client.post(f"/api/generate/jobs/{jid3}/cancel")
                self.assertEqual(cancel_resp.status, 200)
                self.assertEqual((await cancel_resp.json())["job"]["stage"], "cancelled")

                del_resp = await self.client.delete(f"/api/generate/jobs/{jid3}")
                self.assertEqual(del_resp.status, 200)
                missing_resp = await self.client.get(f"/api/generate/jobs/{jid3}")
                self.assertEqual(missing_resp.status, 404)

                # Clear finished jobs -> clears jid & jid2 from queue, while generated videos remain intact
                clear_resp = await self.client.post(
                    "/api/generate/jobs/batch",
                    json={"action": "clear_finished"},
                )
                self.assertEqual(clear_resp.status, 200)
                self.assertEqual((await clear_resp.json())["jobs"], [])
                vids_still_here = (await (await self.client.get("/api/generated-videos")).json())["videos"]
                self.assertGreaterEqual(len(vids_still_here), 1)


class TestTTSResilienceAndCache(unittest.TestCase):
    def test_format_tts_error_sanitizes_capcut_qps_dict(self) -> None:
        from threadstudio.tts.router import format_tts_error

        raw_exc = RuntimeError(
            "TTS Task failed: {'ret': '0', 'errmsg': 'success', 'data': {'tasks': [{'err_code': 40200011, 'err_msg': 'ExceededQPSQuota'}]}}"
        )
        msg = format_tts_error(raw_exc)
        self.assertIn("QPS Quota", msg)
        self.assertNotIn("'ret'", msg)

    def test_capcut_qps_quota_falls_back_to_gender_matched_edge_tts(self) -> None:
        import wave
        from unittest.mock import patch
        from threadstudio.tts.router import TTSRouter

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            router = TTSRouter()
            edge_voices_called: list[str] = []

            def fake_capcut(_text, _voice, _dest, **_kwargs):
                raise RuntimeError("{'err_code': 40200011, 'err_msg': 'ExceededQPSQuota'}")

            def fake_edge(_text, voice, dest, **_kwargs):
                edge_voices_called.append(voice)
                dest.write_bytes(b"fake_mp3")

            def fake_norm(_src, dst_wav, **_kwargs):
                with wave.open(str(dst_wav), "wb") as wf:
                    wf.setnchannels(2)
                    wf.setsampwidth(2)
                    wf.setframerate(44100)
                    wf.writeframes(b"\x00\x00\x00\x00" * 22050)  # 0.5s

            with (
                patch.object(router, "_synth_capcut", side_effect=fake_capcut),
                patch.object(router, "_synth_edge", side_effect=fake_edge),
                patch("threadstudio.tts.router._normalize_to_wav", side_effect=fake_norm),
            ):
                dur_f = router.synthesize_single("Xin chào", "capcut:BV421_vivn_streaming", tmp_dir / "f.wav")
                dur_m = router.synthesize_single("Xin chào", "capcut:BV075_streaming", tmp_dir / "m.wav")

            self.assertAlmostEqual(dur_f, 0.5, places=2)
            self.assertAlmostEqual(dur_m, 0.5, places=2)
            self.assertEqual(edge_voices_called, ["vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural"])

    def test_synthesize_segments_parallel_reuses_valid_wav_on_disk(self) -> None:
        import wave
        from unittest.mock import patch
        from threadstudio.tts.router import TTSRouter

        with tempfile.TemporaryDirectory() as tmp:
            audio_dir = Path(tmp) / "audio"
            audio_dir.mkdir(parents=True, exist_ok=True)
            cached_wav = audio_dir / "00_root.wav"
            with wave.open(str(cached_wav), "wb") as wf:
                wf.setnchannels(2)
                wf.setsampwidth(2)
                wf.setframerate(44100)
                wf.writeframes(b"\x01\x00\x01\x00" * 44100)  # 1.0s valid WAV (>1024 bytes)

            segs = [
                SegmentItem(seg_id="root", is_root_post=True, username="a", raw_text="Câu 1", spoken_text="Câu 1"),
                SegmentItem(seg_id="cmt_01", is_root_post=False, username="b", raw_text="Câu 2", spoken_text="Câu 2"),
            ]
            router = TTSRouter()
            synthesized_targets: list[str] = []

            def fake_single(_txt, _voice, out_wav, **_kwargs):
                synthesized_targets.append(out_wav.name)
                with wave.open(str(out_wav), "wb") as wf:
                    wf.setnchannels(2)
                    wf.setsampwidth(2)
                    wf.setframerate(44100)
                    wf.writeframes(b"\x01\x00\x01\x00" * 35280)  # 0.8s
                return 0.8

            with patch.object(router, "synthesize_single", side_effect=fake_single):
                total_dur = router.synthesize_segments_parallel(segs, audio_dir, reuse_existing=True)

            # `00_root.wav` was reused from disk without calling synthesize_single!
            self.assertEqual(synthesized_targets, ["01_cmt_01.wav"])
            self.assertGreater(total_dur, 1.8)
            self.assertTrue(segs[0].audio_wav_path.endswith("00_root.wav"))
            self.assertTrue(segs[1].audio_wav_path.endswith("01_cmt_01.wav"))

    def test_assign_voices_speaker_consistent_per_author_across_modes(self) -> None:
        from threadstudio.core.models import VoiceAssignMode
        from threadstudio.tts.router import TTSRouter, _is_male_voice_hint

        # Verify female voices containing 'male' substring are never misclassified as male
        self.assertFalse(_is_male_voice_hint("capcut:multi_female_yangguangnv_uranus_bigtts"))
        self.assertFalse(_is_male_voice_hint("capcut:BV421_vivn_streaming"))
        self.assertTrue(_is_male_voice_hint("capcut:multi_male_felipe_uranus_bigtts"))
        self.assertTrue(_is_male_voice_hint("capcut:BV075_streaming"))

        pool = [
            "capcut:BV421_vivn_streaming",
            "capcut:BV075_streaming",
            "capcut:BV074_streaming",
            "edge:vi-VN-NamMinhNeural",
        ]
        router = TTSRouter()

        # 1. RANDOM mode: Author A (root, cmt1, cmt2) shares one voice; Author B (cmt3, cmt5) shares one voice
        segs_random = [
            SegmentItem(seg_id="root", is_root_post=True, username="@AuthorA", raw_text="Post A"),
            SegmentItem(seg_id="cmt_01", is_root_post=False, username="authora", raw_text="Reply A1"),
            SegmentItem(seg_id="cmt_02", is_root_post=False, username="AuthorA", raw_text="Reply A2"),
            SegmentItem(seg_id="cmt_03", is_root_post=False, username="author_b", raw_text="Reply B1"),
            SegmentItem(seg_id="cmt_04", is_root_post=False, username="author_c", raw_text="Reply C1"),
            SegmentItem(seg_id="cmt_05", is_root_post=False, username="@author_b", raw_text="Reply B2"),
        ]
        router.assign_voices(segs_random, pool, mode=VoiceAssignMode.RANDOM.value)
        self.assertEqual(segs_random[0].voice_id, segs_random[1].voice_id)
        self.assertEqual(segs_random[1].voice_id, segs_random[2].voice_id)
        self.assertEqual(segs_random[3].voice_id, segs_random[5].voice_id)
        self.assertNotEqual(segs_random[0].voice_id, segs_random[3].voice_id)

        # Re-running assign_voices on checkpoint resume preserves same author voices
        segs_random.append(
            SegmentItem(seg_id="cmt_06", is_root_post=False, username="authora", raw_text="Reply A3")
        )
        router.assign_voices(segs_random, pool, mode=VoiceAssignMode.RANDOM.value)
        self.assertEqual(segs_random[6].voice_id, segs_random[0].voice_id)

        # 2. ROUND_ROBIN mode: rotates by unique author, not raw segment index
        segs_rr = [
            SegmentItem(seg_id="root", is_root_post=True, username="author_a", raw_text="Post A"),
            SegmentItem(seg_id="cmt_01", is_root_post=False, username="author_a", raw_text="Reply A1"),
            SegmentItem(seg_id="cmt_02", is_root_post=False, username="author_a", raw_text="Reply A2"),
            SegmentItem(seg_id="cmt_03", is_root_post=False, username="author_b", raw_text="Reply B1"),
            SegmentItem(seg_id="cmt_04", is_root_post=False, username="author_c", raw_text="Reply C1"),
            SegmentItem(seg_id="cmt_05", is_root_post=False, username="author_b", raw_text="Reply B2"),
        ]
        router.assign_voices(segs_rr, pool, mode=VoiceAssignMode.ROUND_ROBIN.value)
        self.assertEqual(segs_rr[0].voice_id, pool[0])
        self.assertEqual(segs_rr[1].voice_id, pool[0])
        self.assertEqual(segs_rr[2].voice_id, pool[0])
        self.assertEqual(segs_rr[3].voice_id, pool[1])
        self.assertEqual(segs_rr[5].voice_id, pool[1])
        self.assertEqual(segs_rr[4].voice_id, pool[2])

        # 3. SINGLE mode: everyone uses usable[0]
        segs_single = [
            SegmentItem(seg_id="root", is_root_post=True, username="a", raw_text="1"),
            SegmentItem(seg_id="cmt_01", is_root_post=False, username="b", raw_text="2"),
        ]
        router.assign_voices(segs_single, pool, mode=VoiceAssignMode.SINGLE.value)
        self.assertEqual([s.voice_id for s in segs_single], [pool[0], pool[0]])


class TestYouTubeBrandAccountSwitching(unittest.TestCase):
    def test_publisher_passes_channel_handle_and_name_to_youtube_upload_config(self) -> None:
        from unittest.mock import MagicMock, patch
        from threadstudio.services.publisher import PublishRequest, publish_to_channels
        from uploaders.multi_uploader import map_to_youtube

        weird_lab = SocialChannel(
            platform="youtube",
            account_id="UCcsIJZX8rKdQNdU1mm6NN9Q",
            display_name="Weird Lab",
            profile_id="64994c70-64b3-4946-9353-f586134a79fe",
            provider_id="camoufox",
            handle="@WeirdLabx",
        )
        captured_cfgs = []

        class FakeProvider:
            def run_in_session(self, _profile_id, fn, **_kwargs):
                return fn(MagicMock())

        def fake_run_multi(_ctx, cfg):
            captured_cfgs.append(cfg)
            return {
                "youtube": {
                    "ok": True,
                    "result": {"video_link": "https://youtu.be/abc123", "visibility": "PRIVATE"},
                }
            }

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("threadstudio.services.publisher.get_provider", return_value=FakeProvider()),
            patch(
                "threadstudio.services.publisher._import_multi_uploader",
                side_effect=lambda: (
                    __import__("uploaders.multi_uploader", fromlist=["UnifiedPostConfig"]).UnifiedPostConfig,
                    fake_run_multi,
                ),
            ),
        ):
            vid = Path(tmp) / "short.mp4"
            vid.write_bytes(b"fake-mp4")
            req = PublishRequest(video_path=str(vid), title="Test WeirdLabx", visibility="PRIVATE")
            res = publish_to_channels([weird_lab], req)

        self.assertEqual(len(res), 1)
        self.assertTrue(res[0].ok)
        self.assertEqual(len(captured_cfgs), 1)
        ucfg = captured_cfgs[0]
        self.assertEqual(ucfg.youtube_channel_id, "UCcsIJZX8rKdQNdU1mm6NN9Q")
        self.assertEqual(ucfg.youtube_channel_handle, "@WeirdLabx")
        self.assertEqual(ucfg.youtube_channel_name, "Weird Lab")

        yt_cfg = map_to_youtube(ucfg)
        self.assertEqual(yt_cfg.channel_id, "UCcsIJZX8rKdQNdU1mm6NN9Q")
        self.assertEqual(yt_cfg.channel_handle, "@WeirdLabx")
        self.assertEqual(yt_cfg.channel_name, "Weird Lab")

    def test_detect_mismatch_and_switch_brand_account_by_handle(self) -> None:
        from uploaders.youtube_uploader import (
            UploadConfig,
            _switch_youtube_channel,
            _wait_studio_ready_or_detect_mismatch,
        )

        class FakeLocator:
            def __init__(self, page: "FakePage", kind: str, idx: int = 0) -> None:
                self._page = page
                self._kind = kind
                self._idx = idx

            @property
            def first(self) -> "FakeLocator":
                if self._kind in ("item_selected", "item_opt"):
                    return self
                return FakeLocator(self._page, self._kind, 0)

            def nth(self, idx: int) -> "FakeLocator":
                return FakeLocator(self._page, self._kind, idx)

            def count(self) -> int:
                if self._kind == "items":
                    return len(self._page.accounts) if self._page.switch_menu_open else 0
                if self._kind in ("create", "avatar", "menu", "switch_item", "item_opt"):
                    return 1 if self.is_visible() else 0
                if self._kind == "item_selected":
                    return 1 if self.is_visible() else 0
                return 0

            def is_visible(self) -> bool:
                p = self._page
                if self._kind == "create":
                    return "studio.youtube.com" in p.url and p.active_channel_id == p.studio_target_id
                if self._kind == "avatar":
                    return "www.youtube.com" in p.url
                if self._kind == "menu":
                    return p.menu_open
                if self._kind == "switch_item":
                    return p.menu_open
                if self._kind == "items":
                    return p.switch_menu_open and len(p.accounts) > 0
                if self._kind == "item_selected":
                    return p.switch_menu_open and p.accounts[self._idx]["channel_id"] == p.active_channel_id
                if self._kind == "item_opt":
                    return p.switch_menu_open
                return False

            def wait_for(self, state: str = "visible", timeout: int = 5000) -> None:
                if state == "visible" and not self.is_visible():
                    raise TimeoutError(f"Locator {self._kind} not visible")

            def click(self, **_kwargs) -> None:
                p = self._page
                if self._kind == "avatar":
                    p.menu_open = True
                elif self._kind == "switch_item":
                    p.switch_menu_open = True
                elif self._kind == "item_opt":
                    p.active_channel_id = p.accounts[self._idx]["channel_id"]
                    p.menu_open = False
                    p.switch_menu_open = False
                    p.url = "https://www.youtube.com/"

            def locator(self, sel: str) -> "FakeLocator":
                if "has-secondary" in sel:
                    return FakeLocator(self._page, "switch_item")
                if "yt-icon#selected" in sel:
                    return FakeLocator(self._page, "item_selected", self._idx)
                if 'role="option"' in sel:
                    return FakeLocator(self._page, "item_opt", self._idx)
                return FakeLocator(self._page, "none")

            def evaluate(self, _script: str):
                acc = self._page.accounts[self._idx]
                return {
                    "title": acc["name"],
                    "text": f"{acc['name']}\n{acc['handle']}\n{acc['subs']}",
                    "dataJson": "{}",
                }

        class FakePage:
            def __init__(self) -> None:
                self.url = ""
                self.active_channel_id = "UC86mVBPsYeNdVe0Ngc-j47w"  # Currently on Prompt Box!
                self.studio_target_id = ""
                self.menu_open = False
                self.switch_menu_open = False
                self.accounts = [
                    {
                        "channel_id": "UC86mVBPsYeNdVe0Ngc-j47w",
                        "name": "Prompt Box",
                        "handle": "@PromptBoxx",
                        "subs": "12 subscribers",
                    },
                    {
                        "channel_id": "UCcsIJZX8rKdQNdU1mm6NN9Q",
                        "name": "Weird Lab",
                        "handle": "@WeirdLabx",
                        "subs": "5 subscribers",
                    },
                ]

            def goto(self, url: str, **_kwargs) -> None:
                self.url = url
                self.menu_open = False
                self.switch_menu_open = False
                if "/channel/" in url:
                    self.studio_target_id = url.rsplit("/channel/", 1)[-1]

            def locator(self, sel: str) -> FakeLocator:
                if 'aria-label="Create"' in sel:
                    return FakeLocator(self, "create")
                if "button#avatar-btn" in sel:
                    return FakeLocator(self, "avatar")
                if "ytd-multi-page-menu-renderer" in sel:
                    return FakeLocator(self, "menu")
                if "ytd-account-item-renderer" in sel:
                    return FakeLocator(self, "items")
                return FakeLocator(self, "none")

            def evaluate(self, _script: str):
                # Studio shows permission mismatch when active Brand Account != requested channel
                if "studio.youtube.com" in self.url and self.active_channel_id != self.studio_target_id:
                    return True
                return False

            def wait_for_timeout(self, _ms: int) -> None:
                pass

        page = FakePage()
        cfg = UploadConfig(
            channel_id="UCcsIJZX8rKdQNdU1mm6NN9Q",
            video_path="/tmp/fake.mp4",
            channel_handle="@WeirdLabx",
            channel_name="Weird Lab",
        )

        # 1. Opening Weird Lab while session is on Prompt Box detects mismatch quickly (returns False)
        page.goto(f"https://studio.youtube.com/channel/{cfg.channel_id}")
        self.assertFalse(_wait_studio_ready_or_detect_mismatch(page, cfg.channel_id, timeout_ms=5000))

        # 2. _switch_youtube_channel switches active Brand Account to @WeirdLabx and reopens Studio
        switched = _switch_youtube_channel(page, cfg)
        self.assertTrue(switched)
        self.assertEqual(page.active_channel_id, "UCcsIJZX8rKdQNdU1mm6NN9Q")
        self.assertEqual(page.url, "https://studio.youtube.com/channel/UCcsIJZX8rKdQNdU1mm6NN9Q")
        self.assertTrue(_wait_studio_ready_or_detect_mismatch(page, cfg.channel_id, timeout_ms=3000))


class TestDynamicStageSolverAndCompositor(unittest.TestCase):
    def test_stage_solver_clamps_card_and_pushes_sub_video_only_on_collision(self) -> None:
        from threadstudio.core.models import (
            STAGE_SAFE_BOTTOM_PCT,
            STAGE_SAFE_TOP_PCT,
            STAGE_SNAP_GAP_PCT,
            LayoutConfig,
            solve_stage_layout_pct,
            solve_stage_layout_px,
        )

        # 1. Short comment card: stays around card_y_pct=28, sub_video stays stationary at sub_y_pct=64
        cfg = LayoutConfig(
            card_x_pct=50.0,
            card_y_pct=28.0,
            card_scale_pct=108.0,
            sub_enabled=True,
            sub_auto_adjust=True,
            sub_x_pct=50.0,
            sub_y_pct=64.0,
            sub_w_pct=86.0,
            sub_h_pct=26.0,
        )
        short = solve_stage_layout_pct(cfg, card_h_pct=16.0)
        self.assertFalse(short.sub_pushed)
        self.assertAlmostEqual(short.card_top_pct, 20.0, places=2)
        self.assertAlmostEqual(short.sub_top_pct, 51.0, places=2)  # 64 - 26/2

        # 2. Tall root post card (card_h_pct=60): desired top (28 - 30 = -2%) hits top border -> clamps to SAFE_TOP (2%)
        #    and pushes bottom to 62%, colliding with sub_video (51%) -> sub_video docks at 62 + 1.25 = 63.25%!
        tall = solve_stage_layout_pct(cfg, card_h_pct=60.0)
        self.assertTrue(tall.sub_pushed)
        self.assertAlmostEqual(tall.card_top_pct, STAGE_SAFE_TOP_PCT, places=2)
        self.assertAlmostEqual(tall.sub_top_pct, 60.0 + STAGE_SAFE_TOP_PCT + STAGE_SNAP_GAP_PCT, places=2)
        self.assertLessEqual(tall.sub_top_pct + tall.sub_h_pct, 100.0 - STAGE_SAFE_BOTTOM_PCT + 1e-6)

        # 3. With sub_auto_adjust=False: card still clamps inside screen, but sub_video stays fixed at 51%
        cfg_fixed = LayoutConfig(**{**cfg.to_dict(), "sub_auto_adjust": False})
        tall_fixed = solve_stage_layout_pct(cfg_fixed, card_h_pct=60.0)
        self.assertFalse(tall_fixed.sub_pushed)
        self.assertAlmostEqual(tall_fixed.card_top_pct, STAGE_SAFE_TOP_PCT, places=2)
        self.assertAlmostEqual(tall_fixed.sub_top_pct, 51.0, places=2)

        # 4. Sub-video placed intentionally ABOVE a bottom comment card must NOT be teleported downward
        cfg_sub_top = LayoutConfig(
            card_x_pct=50.0,
            card_y_pct=78.0,
            sub_enabled=True,
            sub_auto_adjust=True,
            sub_x_pct=50.0,
            sub_y_pct=22.0,
            sub_w_pct=86.0,
            sub_h_pct=24.0,
        )
        above = solve_stage_layout_pct(cfg_sub_top, card_h_pct=18.0)
        self.assertFalse(above.sub_pushed)
        self.assertAlmostEqual(above.sub_top_pct, 10.0, places=2)

        # 5. Pixel solver produces even yuv420p-safe dimensions & stays within 1080x1920
        px = solve_stage_layout_px(cfg, orig_card_w=920, orig_card_h=2400)  # oversized card auto-fits
        self.assertEqual(px.card_w % 2, 0)
        self.assertEqual(px.card_h % 2, 0)
        self.assertEqual(px.sub_w % 2, 0)
        self.assertEqual(px.sub_h % 2, 0)
        self.assertGreaterEqual(px.card_top, 0)
        self.assertLessEqual(px.card_top + px.card_h, 1920)
        self.assertLessEqual(px.sub_top + px.sub_h, 1920)

    def test_ffmpeg_compositor_builds_dynamic_sub_y_timeline_expression(self) -> None:
        from PIL import Image
        import subprocess
        from threadstudio.core.ffmpeg_utils import get_ffmpeg_cmd
        from threadstudio.render.ffmpeg_compositor import _build_compositor_filter_graph

        with tempfile.TemporaryDirectory() as tmp:
            cards_dir = Path(tmp)
            tall_png = cards_dir / "00_root.png"
            short1_png = cards_dir / "01_cmt1.png"
            short2_png = cards_dir / "02_cmt2.png"

            Image.new("RGBA", (920, 1180), (255, 255, 255, 255)).save(tall_png)
            Image.new("RGBA", (920, 260), (255, 255, 255, 255)).save(short1_png)
            Image.new("RGBA", (920, 260), (255, 255, 255, 255)).save(short2_png)

            segs = [
                SegmentItem(
                    seg_id="root",
                    is_root_post=True,
                    username="u0",
                    card_png_path=str(tall_png),
                    start_sec=0.0,
                    end_sec=4.5,
                ),
                SegmentItem(
                    seg_id="c1",
                    is_root_post=False,
                    username="u1",
                    card_png_path=str(short1_png),
                    start_sec=4.5,
                    end_sec=8.0,
                ),
                SegmentItem(
                    seg_id="c2",
                    is_root_post=False,
                    username="u2",
                    card_png_path=str(short2_png),
                    start_sec=8.0,
                    end_sec=11.2,
                ),
            ]
            layout = LayoutConfig(sub_enabled=True, sub_auto_adjust=True)
            chains, boxes = _build_compositor_filter_graph(segs, layout, has_sub_reel=True)

            # Segment 0 (tall) pushes sub_top down; segments 1 & 2 (short) coalesce into one resting run
            self.assertTrue(boxes[0].sub_pushed)
            self.assertFalse(boxes[1].sub_pushed)
            self.assertGreater(boxes[0].sub_top, boxes[1].sub_top)
            self.assertEqual(boxes[1].sub_top, boxes[2].sub_top)

            joined = ";".join(chains)
            expected_expr = f"y='if(lt(t,4.500),{boxes[0].sub_top},{boxes[1].sub_top})'"
            self.assertIn(expected_expr, joined)

            # Verify real FFmpeg parses and executes the generated filter_complex without syntax error
            ffmpeg_bin = get_ffmpeg_cmd()
            probe = subprocess.run(
                [
                    ffmpeg_bin,
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=black:s=1080x1920:d=0.2",
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=r=44100:cl=stereo:d=0.2",
                    "-f",
                    "lavfi",
                    "-i",
                    f"color=c=blue:s={boxes[0].sub_w}x{boxes[0].sub_h}:d=0.2",
                    "-loop",
                    "1",
                    "-t",
                    "0.2",
                    "-i",
                    str(tall_png),
                    "-loop",
                    "1",
                    "-t",
                    "0.2",
                    "-i",
                    str(short1_png),
                    "-loop",
                    "1",
                    "-t",
                    "0.2",
                    "-i",
                    str(short2_png),
                    "-filter_complex",
                    joined,
                    "-map",
                    "[vfinal]",
                    "-frames:v",
                    "2",
                    "-f",
                    "null",
                    "-",
                ],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(probe.returncode, 0, msg=probe.stderr)


class TestGeneratedVideoCoverArtAPI(AioHTTPTestCase):
    async def get_application(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.output_dir = root / "output"
        self.upload_store = UploadStore(
            upload_dir=root / "uploads",
            output_dir=self.output_dir,
            thumbnail_dir=root / "thumbs",
        )
        self.settings = AppSettings(output_root=str(self.output_dir))
        self.job_manager = JobManager(store_path=root / "web_jobs.json", max_concurrent_jobs=1)
        self.gen_manager = GenerationManager(
            self.settings,
            store_path=root / "web_gen_jobs.json",
            emit_event=self.job_manager.emit_event,
            upload_store=self.upload_store,
        )
        dist_dir = root / "dist"
        dist_dir.mkdir(parents=True, exist_ok=True)
        (dist_dir / "index.html").write_text("<html></html>", encoding="utf-8")
        return create_app(
            settings=self.settings,
            channel_store=ChannelStore(path=root / "channels.json"),
            upload_store=self.upload_store,
            job_manager=self.job_manager,
            generation_manager=self.gen_manager,
            dist_dir=dist_dir,
            register_default_providers=False,
        )

    async def tearDownAsync(self) -> None:
        self.gen_manager._pipeline._executor.shutdown(wait=False)
        await super().tearDownAsync()
        self._tmp.cleanup()

    async def test_generated_videos_cover_thumbnail_auto_override_and_video_fallback(self) -> None:
        import json
        from PIL import Image

        # 1. Video WITH root & comment thumbnails -> auto-picks root thumbnail as thumbnail_url
        with_img_dir = self.output_dir / "threads-with-img"
        cache_dir = with_img_dir / "media-cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        mp4_a = with_img_dir / "co_anh.mp4"
        mp4_a.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 128)
        root_img = cache_dir / "root_img_0.jpg"
        cmt_img = cache_dir / "cmt_01_img_0.jpg"
        Image.new("RGB", (600, 900), (220, 50, 50)).save(root_img, format="JPEG")
        Image.new("RGB", (600, 900), (50, 220, 50)).save(cmt_img, format="JPEG")
        (with_img_dir / "content-reviewed.json").write_text(
            json.dumps(
                [
                    {"seg_id": "c1", "is_root_post": False, "username": "u1", "enabled": True, "image_locals": [str(cmt_img)]},
                    {"seg_id": "root", "is_root_post": True, "username": "op", "enabled": True, "image_locals": [str(root_img)]},
                ]
            ),
            encoding="utf-8",
        )
        (with_img_dir / "co_anh.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "id": "vid-a",
                    "title": "Bài có ảnh",
                    "video_rel_path": "threads-with-img/co_anh.mp4",
                    "publish_status": "pending",
                }
            ),
            encoding="utf-8",
        )

        # 2. Video WITHOUT any post/comment image -> thumbnail_url is empty (UI falls back to <video>)
        no_img_dir = self.output_dir / "threads-no-img"
        no_img_dir.mkdir(parents=True, exist_ok=True)
        mp4_b = no_img_dir / "khong_anh.mp4"
        mp4_b.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 128)
        (no_img_dir / "content-reviewed.json").write_text(
            json.dumps([{"seg_id": "root", "is_root_post": True, "username": "op", "enabled": True, "image_locals": []}]),
            encoding="utf-8",
        )
        (no_img_dir / "khong_anh.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "id": "vid-b",
                    "title": "Bài thuần chữ",
                    "video_rel_path": "threads-no-img/khong_anh.mp4",
                    "publish_status": "pending",
                }
            ),
            encoding="utf-8",
        )

        resp = await self.client.get("/api/generated-videos")
        self.assertEqual(resp.status, 200)
        by_id = {v["id"]: v for v in (await resp.json())["videos"]}
        self.assertIn("root_img_0.jpg", by_id["vid-a"]["selected_thumbnail_id"])
        self.assertTrue(by_id["vid-a"]["thumbnail_url"].startswith("/api/thumbnails/preview?thumbnail_id="))
        self.assertIsNone(by_id["vid-b"]["selected_thumbnail_id"])
        self.assertEqual(by_id["vid-b"]["thumbnail_url"], "")

        # 3. Selecting the 2nd comment thumbnail updates sidecar and cover art URL
        cmt_tid = "out:threads-with-img/media-cache/cmt_01_img_0.jpg"
        put_resp = await self.client.put(
            "/api/generated-videos/thumbnail",
            json={
                "video_rel_path": "threads-with-img/co_anh.mp4",
                "thumbnail_id": cmt_tid,
            },
        )
        self.assertEqual(put_resp.status, 200)
        put_data = await put_resp.json()
        self.assertEqual(put_data["selected_thumbnail_id"], cmt_tid)
        self.assertIn("cmt_01_img_0.jpg", put_data["thumbnail_url"])

        # 4. Explicitly clearing thumbnail ("") switches video back to empty thumbnail_url (<video> fallback)
        clr_resp = await self.client.put(
            "/api/generated-videos/thumbnail",
            json={
                "video_rel_path": "threads-with-img/co_anh.mp4",
                "thumbnail_id": "",
            },
        )
        self.assertEqual(clr_resp.status, 200)
        self.assertEqual((await clr_resp.json())["thumbnail_url"], "")


class TestGenericWarningPipelineAndYouTubePopup(AioHTTPTestCase):
    async def get_application(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.channel_store = ChannelStore(path=root / "channels.json")
        self.yt_ch = SocialChannel(
            platform="youtube",
            account_id="UC_WEIRD",
            display_name="Weird Lab",
            profile_id="prof-w",
            provider_id="camoufox",
            handle="@WeirdLabx",
        )
        self.channel_store.upsert_many([self.yt_ch])

        self.output_dir = root / "output"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.upload_store = UploadStore(
            upload_dir=root / "uploads",
            output_dir=self.output_dir,
            thumbnail_dir=root / "thumbs",
        )

        self._mode = "unverified"

        def fake_publish(channels, _req, **_kwargs):
            from threadstudio.services.publisher import ChannelWarning, build_channel_warning

            out = []
            for ch in channels:
                if self._mode == "unverified":
                    out.append(
                        PublishChannelResult(
                            channel=ch,
                            ok=True,
                            detail="Thành công (PRIVATE) · ⚠ Video đã đăng nhưng chưa gắn được Thumbnail",
                            video_link="https://youtube.com/shorts/weird01",
                            warnings=[
                                build_channel_warning("yt_thumb_phone_verify"),
                                ChannelWarning(
                                    code="metadata_truncated",
                                    badge="Đã cắt gọn nội dung",
                                    message="Tiêu đề vượt 100 ký tự nên đã cắt gọn.",
                                    scope="job",
                                ),
                            ],
                        )
                    )
                else:
                    out.append(
                        PublishChannelResult(
                            channel=ch,
                            ok=True,
                            detail="Thành công (PRIVATE)",
                            video_link="https://youtube.com/shorts/weird02",
                            warnings=[],
                            cleared_warning_codes=["yt_thumb_phone_verify"],
                        )
                    )
            return out

        self.job_manager = JobManager(
            store_path=root / "web_jobs.json",
            max_concurrent_jobs=1,
            publish_fn=fake_publish,
        )
        dist_dir = root / "dist"
        dist_dir.mkdir(parents=True, exist_ok=True)
        (dist_dir / "index.html").write_text("<html></html>", encoding="utf-8")
        settings = AppSettings(output_root=str(self.output_dir))
        return create_app(
            settings=settings,
            channel_store=self.channel_store,
            upload_store=self.upload_store,
            job_manager=self.job_manager,
            dist_dir=dist_dir,
            register_default_providers=False,
        )

    async def tearDownAsync(self) -> None:
        await super().tearDownAsync()
        self._tmp.cleanup()

    def test_youtube_upload_thumbnail_button1_popup_and_verified_flow(self) -> None:
        from uploaders.youtube_uploader import _upload_thumbnail

        class _FakeChooserCtx:
            def __init__(self, should_open: bool, sink: list[str]) -> None:
                self._should_open = should_open
                self._sink = sink
                self.value = self

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                if not self._should_open:
                    raise TimeoutError("FileChooser did not open because phone-verify popup appeared")
                return False

            def set_files(self, path: str) -> None:
                self._sink.append(path)

        class _FakeThumbLoc:
            def __init__(self, kind: str) -> None:
                self._kind = kind

            @property
            def first(self):
                return self

            def wait_for(self, **_kw) -> None:
                pass

            def scroll_into_view_if_needed(self) -> None:
                pass

            def count(self) -> int:
                return 0 if self._kind == "err" else 1

            def is_visible(self) -> bool:
                return self._kind != "err"

            def is_disabled(self) -> bool:
                return False

            def get_attribute(self, _name: str):
                return None

            def click(self) -> None:
                pass

            def locator(self, sel: str):
                if "error-tip-container" in sel:
                    return _FakeThumbLoc("err")
                if "select-button" in sel:
                    return _FakeThumbLoc("btn")
                return _FakeThumbLoc("inp")

            def evaluate(self, _script: str):
                return {
                    "found": True,
                    "hasSelected": True,
                    "isUploading": False,
                    "activeSpinner": False,
                    "imgOk": True,
                    "isSavingDraft": False,
                }

        class _FakeDialog:
            def locator(self, _sel: str):
                return _FakeThumbLoc("editor")

        class _FakePage:
            def __init__(self, verified: bool) -> None:
                self.verified = verified
                self.chosen_files: list[str] = []
                self.cancelled_popup = False

            def expect_file_chooser(self, **_kw):
                return _FakeChooserCtx(self.verified, self.chosen_files)

            def wait_for_timeout(self, _ms: int) -> None:
                pass

            def evaluate(self, _script: str):
                if not self.verified and not self.cancelled_popup:
                    self.cancelled_popup = True
                    return "Unlock more on YouTube\nTo add custom thumbnails, verify your phone number."
                return ""

        with tempfile.TemporaryDirectory() as tmp:
            thumb_file = Path(tmp) / "cover.jpg"
            thumb_file.write_bytes(b"fake-jpg")

            # Case A: Unverified channel pops up "Unlock more on YouTube" -> cancels popup & returns yt_thumb_phone_verify
            unverified_page = _FakePage(verified=False)
            ok_u, code_u, note_u = _upload_thumbnail(unverified_page, _FakeDialog(), str(thumb_file))
            self.assertFalse(ok_u)
            self.assertEqual(code_u, "yt_thumb_phone_verify")
            self.assertIn("xác minh SĐT", note_u)
            self.assertTrue(unverified_page.cancelled_popup)

            # Case B: Verified channel opens FileChooser on Button #1 -> uploads & confirms 3 stable ticks
            verified_page = _FakePage(verified=True)
            ok_v, code_v, note_v = _upload_thumbnail(verified_page, _FakeDialog(), str(thumb_file))
            self.assertTrue(ok_v)
            self.assertEqual(code_v, "")
            self.assertEqual(note_v, "")
            self.assertEqual(len(verified_page.chosen_files), 1)

    async def test_multi_warning_persistence_clear_and_non_duplicate_retry(self) -> None:
        vid = self.output_dir / "clip.mp4"
        vid.write_bytes(b"fake-mp4")

        # 1. Publish when channel is unverified -> emits both channel-scoped and job-scoped warnings
        resp = await self.client.post(
            "/api/publish",
            json={
                "source_type": "output",
                "source_id": "clip.mp4",
                "channel_uids": [self.yt_ch.uid],
                "title": "Test Multi Warning",
                "description": "",
                "keywords": ["shorts"],
                "visibility": "PRIVATE",
                "publish_at": None,
                "dry_run": False,
            },
        )
        self.assertEqual(resp.status, 202)
        job_id = (await resp.json())["job"]["id"]

        job_data = None
        for _ in range(30):
            await asyncio.sleep(0.05)
            r = await self.client.get(f"/api/jobs/{job_id}")
            job_data = (await r.json())["job"]
            if job_data["status"] == "completed":
                break

        self.assertIsNotNone(job_data)
        self.assertEqual(job_data["status"], "completed")
        ch_res = job_data["channels"][0]
        self.assertEqual(ch_res["status"], "success")
        self.assertEqual(ch_res["detail"], "Thành công (PRIVATE)")
        self.assertEqual(len(ch_res["warnings"]), 2)
        self.assertEqual(ch_res["warnings"][0]["code"], "yt_thumb_phone_verify")
        self.assertEqual(ch_res["warnings"][1]["code"], "metadata_truncated")

        # Crucial safety invariant: retrying a warning-only job MUST reject (400) so we never duplicate uploads!
        retry_resp = await self.client.post(f"/api/jobs/{job_id}/retry")
        self.assertEqual(retry_resp.status, 400)

        # 2. Only `scope == 'channel'` warning is persisted onto GET /api/channels
        ch_list_resp = await self.client.get("/api/channels")
        channels_payload = (await ch_list_resp.json())["channels"]
        self.assertEqual(len(channels_payload[0]["warnings"]), 1)
        self.assertEqual(channels_payload[0]["warnings"][0]["code"], "yt_thumb_phone_verify")

        # 3. Manual clear-warning endpoint works, and re-publishing after verification auto-clears too
        self._mode = "verified"
        resp2 = await self.client.post(
            "/api/publish",
            json={
                "source_type": "output",
                "source_id": "clip.mp4",
                "channel_uids": [self.yt_ch.uid],
                "title": "After Phone Verified",
                "description": "",
                "keywords": ["shorts"],
                "visibility": "PRIVATE",
                "publish_at": None,
                "dry_run": False,
            },
        )
        job2_id = (await resp2.json())["job"]["id"]
        for _ in range(30):
            await asyncio.sleep(0.05)
            r2 = await self.client.get(f"/api/jobs/{job2_id}")
            if (await r2.json())["job"]["status"] == "completed":
                break

        ch_list_after = (await (await self.client.get("/api/channels")).json())["channels"]
        self.assertEqual(ch_list_after[0]["warnings"], [])


class TestScheduledVideoAndDeleteAPI(AioHTTPTestCase):
    async def get_application(self):
        import threading

        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.output_dir = root / "output"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.upload_store = UploadStore(
            upload_dir=root / "uploads",
            output_dir=self.output_dir,
            thumbnail_dir=root / "thumbs",
        )
        self.channel_store = ChannelStore(path=root / "channels.json")
        self.yt_ch = SocialChannel(
            platform="youtube",
            account_id="UC_SCHED",
            display_name="Sched YT",
            profile_id="prof-s",
            provider_id="camoufox",
        )
        self.channel_store.upsert(self.yt_ch)

        self._gate = threading.Event()
        self._gate.set()
        self._fail_next = False

        def fake_publish(channels, _req, **_kwargs):
            self._gate.wait(timeout=5.0)
            if self._fail_next:
                self._fail_next = False
                return [
                    PublishChannelResult(channel=ch, ok=False, detail="Simulated network failure")
                    for ch in channels
                ]
            return [
                PublishChannelResult(
                    channel=ch,
                    ok=True,
                    detail="Thành công",
                    video_link="https://youtu.be/sched123",
                )
                for ch in channels
            ]

        self.settings = AppSettings(output_root=str(self.output_dir))
        self.job_manager = JobManager(
            store_path=root / "web_jobs.json",
            max_concurrent_jobs=1,
            publish_fn=fake_publish,
        )
        self.gen_manager = GenerationManager(
            self.settings,
            store_path=root / "web_gen_jobs.json",
            emit_event=self.job_manager.emit_event,
            upload_store=self.upload_store,
        )
        dist_dir = root / "dist"
        dist_dir.mkdir(parents=True, exist_ok=True)
        (dist_dir / "index.html").write_text("<html></html>", encoding="utf-8")
        return create_app(
            settings=self.settings,
            channel_store=self.channel_store,
            upload_store=self.upload_store,
            job_manager=self.job_manager,
            generation_manager=self.gen_manager,
            dist_dir=dist_dir,
            register_default_providers=False,
        )

    async def tearDownAsync(self) -> None:
        self._gate.set()
        self.gen_manager._pipeline._executor.shutdown(wait=False)
        await super().tearDownAsync()
        self._tmp.cleanup()

    async def test_scheduled_publish_auto_transitions_and_safe_project_delete(self) -> None:
        import json
        from datetime import datetime, timedelta

        # 1. Seed a generated project folder with sub-assets and matching VideoJob
        proj_dir = self.output_dir / "threads-20261118-sched001"
        (proj_dir / "audio").mkdir(parents=True, exist_ok=True)
        (proj_dir / "cards").mkdir(parents=True, exist_ok=True)
        (proj_dir / "audio" / "00_root.wav").write_bytes(b"RIFFfake")
        (proj_dir / "cards" / "00_root.png").write_bytes(b"PNGfake")
        mp4_path = proj_dir / "sched_demo.mp4"
        mp4_path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 128)

        vjob = VideoJob(
            job_id="sched001",
            source_url="https://www.threads.com/@u/post/SCHED",
            output_dir=str(proj_dir),
            output_mp4=str(mp4_path),
            stage="completed",
            segments=[SegmentItem(seg_id="root", is_root_post=True, username="u", raw_text="Lịch đăng")],
        )
        self.gen_manager._pipeline.jobs[vjob.job_id] = vjob
        self.gen_manager._pipeline.job_order.append(vjob.job_id)
        sidecar_path = self.gen_manager.write_sidecar_for_job(vjob, mp4_path)

        # 2. Publish with a future publish_at -> sidecar becomes "scheduled"
        future_iso = (datetime.now() + timedelta(hours=2)).isoformat(timespec="minutes")
        pub_resp = await self.client.post(
            "/api/publish",
            json={
                "source_type": "output",
                "source_id": "threads-20261118-sched001/sched_demo.mp4",
                "channel_uids": [self.yt_ch.uid],
                "title": "Scheduled Video",
                "visibility": "PUBLIC",
                "publish_at": future_iso,
            },
        )
        self.assertEqual(pub_resp.status, 202)
        pub_job_id = (await pub_resp.json())["job"]["id"]
        for _ in range(30):
            await asyncio.sleep(0.05)
            st = (await (await self.client.get(f"/api/jobs/{pub_job_id}")).json())["job"]["status"]
            if st in ("completed", "failed"):
                break
        self.assertEqual(st, "completed")

        vids1 = (await (await self.client.get("/api/generated-videos")).json())["videos"]
        self.assertEqual(vids1[0]["publish_status"], "scheduled")
        self.assertEqual(vids1[0]["scheduled_at"], future_iso)

        # 3. A failed follow-up publish must restore "scheduled", NOT downgrade to "pending"
        self._fail_next = True
        pub_fail = await self.client.post(
            "/api/publish",
            json={
                "source_type": "output",
                "source_id": "threads-20261118-sched001/sched_demo.mp4",
                "channel_uids": [self.yt_ch.uid],
                "title": "Retry Fail",
                "visibility": "PUBLIC",
            },
        )
        fail_job_id = (await pub_fail.json())["job"]["id"]
        for _ in range(30):
            await asyncio.sleep(0.05)
            st2 = (await (await self.client.get(f"/api/jobs/{fail_job_id}")).json())["job"]["status"]
            if st2 in ("completed", "failed"):
                break
        self.assertEqual(st2, "failed")
        vids_restored = (await (await self.client.get("/api/generated-videos")).json())["videos"]
        self.assertEqual(vids_restored[0]["publish_status"], "scheduled")
        self.assertEqual(vids_restored[0]["scheduled_at"], future_iso)

        # 4. Simulate scheduled_at passing -> GET /api/generated-videos reconciles to "published"
        raw_sc = json.loads(sidecar_path.read_text(encoding="utf-8"))
        raw_sc["scheduled_at"] = (datetime.now() - timedelta(minutes=2)).isoformat(timespec="minutes")
        sidecar_path.write_text(json.dumps(raw_sc, ensure_ascii=False, indent=2), encoding="utf-8")

        vids2 = (await (await self.client.get("/api/generated-videos")).json())["videos"]
        self.assertEqual(vids2[0]["publish_status"], "published")
        self.assertEqual(vids2[0]["scheduled_at"], "")
        persisted_sc = json.loads(sidecar_path.read_text(encoding="utf-8"))
        self.assertEqual(persisted_sc["publish_status"], "published")

        # 5. Deletion is blocked with 409 Conflict while a publish job is actively running
        self._gate.clear()
        active_pub = await self.client.post(
            "/api/publish",
            json={
                "source_type": "output",
                "source_id": "threads-20261118-sched001/sched_demo.mp4",
                "channel_uids": [self.yt_ch.uid],
                "title": "Busy",
                "visibility": "PUBLIC",
            },
        )
        active_jid = (await active_pub.json())["job"]["id"]
        await asyncio.sleep(0.05)
        conflict_del = await self.client.delete(
            "/api/generated-videos?video_rel_path=threads-20261118-sched001/sched_demo.mp4"
        )
        self.assertEqual(conflict_del.status, 409)
        self.assertTrue(proj_dir.exists())

        self._gate.set()
        for _ in range(30):
            await asyncio.sleep(0.05)
            if (await (await self.client.get(f"/api/jobs/{active_jid}")).json())["job"]["status"] == "completed":
                break

        # 6. Path traversal rejected
        trav_del = await self.client.delete("/api/generated-videos?video_rel_path=../secret.mp4")
        self.assertEqual(trav_del.status, 404)

        # 7. Deleting the generated video deletes the entire project dir AND cleans up the VideoJob
        ok_del = await self.client.delete(
            "/api/generated-videos?video_rel_path=threads-20261118-sched001/sched_demo.mp4"
        )
        self.assertEqual(ok_del.status, 200)
        del_payload = await ok_del.json()
        self.assertEqual(del_payload["deleted_project_dir"], "threads-20261118-sched001")
        self.assertEqual(del_payload["deleted_job_id"], "sched001")
        self.assertFalse(proj_dir.exists())
        self.assertNotIn("sched001", self.gen_manager._pipeline.jobs)

        # 8. Deleting a root-level flat file under output/ never wipes output_dir itself
        flat_mp4 = self.output_dir / "flat_only.mp4"
        flat_json = self.output_dir / "flat_only.json"
        flat_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
        flat_json.write_text(
            json.dumps({"version": 1, "id": "vid-flat", "video_rel_path": "flat_only.mp4"}),
            encoding="utf-8",
        )
        flat_del = await self.client.delete("/api/generated-videos?video_rel_path=flat_only.mp4")
        self.assertEqual(flat_del.status, 200)
        self.assertEqual((await flat_del.json())["deleted_project_dir"], "")
        self.assertFalse(flat_mp4.exists())
        self.assertFalse(flat_json.exists())
        self.assertTrue(self.output_dir.is_dir())


class TestAudioMixSlidersAndStudioSettingsAPI(AioHTTPTestCase):
    async def get_application(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.output_dir = root / "output"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.settings_path = root / "settings.json"

        self.bg_dir = root / "bg"
        self.sub_dir = root / "sub"
        self.bgm_dir = root / "bgm"
        self.sfx_dir = root / "sfx"
        for d in (self.bg_dir, self.sub_dir, self.bgm_dir, self.sfx_dir):
            d.mkdir(parents=True, exist_ok=True)
        (self.bg_dir / "bg1.mp4").write_bytes(b"bg")
        (self.bgm_dir / "lofi.mp3").write_bytes(b"bgm")
        (self.sfx_dir / "pop.mp3").write_bytes(b"sfx")
        (self.sfx_dir / "boom.wav").write_bytes(b"sfx2")

        from threadstudio.core.models import MediaConfig

        self.settings = AppSettings(
            output_root=str(self.output_dir),
            gemini_api_key="AIzaTestInitialKey9876",
            gemini_model="gemini-3.8-flash",
            media=MediaConfig(
                bg_video_dir=str(self.bg_dir),
                sub_video_dir=str(self.sub_dir),
                bgm_dir=str(self.bgm_dir),
                sfx_dir=str(self.sfx_dir),
                bgm_enabled=True,
                bgm_volume_pct=20,
                sfx_enabled=False,
                sfx_volume_pct=40,
            ),
        )
        self.settings.save(self.settings_path)
        self.channel_store = ChannelStore(path=root / "channels.json")
        self.job_manager = JobManager(store_path=root / "web_jobs.json", max_concurrent_jobs=1)
        self.gen_manager = GenerationManager(
            self.settings,
            store_path=root / "web_gen_jobs.json",
            emit_event=self.job_manager.emit_event,
        )
        dist_dir = root / "dist"
        dist_dir.mkdir(parents=True, exist_ok=True)
        (dist_dir / "index.html").write_text("<html><body>Settings Test</body></html>", encoding="utf-8")

        return create_app(
            settings=self.settings,
            settings_path=self.settings_path,
            channel_store=self.channel_store,
            upload_store=UploadStore(upload_dir=root / "uploads", output_dir=self.output_dir),
            job_manager=self.job_manager,
            generation_manager=self.gen_manager,
            dist_dir=dist_dir,
            register_default_providers=False,
        )

    async def tearDownAsync(self) -> None:
        self.gen_manager._pipeline._executor.shutdown(wait=False)
        self.job_manager.shutdown()
        await super().tearDownAsync()
        self._tmp.cleanup()

    async def test_generate_snapshots_bgm_and_sfx_sliders_including_zero(self) -> None:
        from unittest.mock import patch

        with patch.object(self.gen_manager._pipeline, "enqueue_jobs", return_value=None) as mock_enq:
            resp_a = await self.client.post(
                "/api/generate",
                json={
                    "urls": ["https://www.threads.com/@a/post/P1"],
                    "bgm_volume_pct": 35,
                    "sfx_volume_pct": 55,
                },
            )
            self.assertEqual(resp_a.status, 202)
            dto_a = (await resp_a.json())["jobs"][0]
            self.assertTrue(dto_a["bgm_enabled"])
            self.assertEqual(dto_a["bgm_volume_pct"], 35)
            self.assertTrue(dto_a["sfx_enabled"])
            self.assertEqual(dto_a["sfx_volume_pct"], 55)

            job_a = mock_enq.call_args[0][0][0]
            self.assertEqual(job_a.media.bgm_volume_pct, 35)
            self.assertTrue(job_a.media.bgm_enabled)
            self.assertEqual(job_a.media.sfx_volume_pct, 55)
            self.assertTrue(job_a.media.sfx_enabled)

            # Explicit 0% must mute rather than falling back to defaults!
            resp_b = await self.client.post(
                "/api/generate",
                json={
                    "urls": ["https://www.threads.com/@b/post/P2"],
                    "bgm_volume_pct": 0,
                    "sfx_volume_pct": 0,
                },
            )
            self.assertEqual(resp_b.status, 202)
            dto_b = (await resp_b.json())["jobs"][0]
            self.assertFalse(dto_b["bgm_enabled"])
            self.assertEqual(dto_b["bgm_volume_pct"], 0)
            self.assertFalse(dto_b["sfx_enabled"])
            self.assertEqual(dto_b["sfx_volume_pct"], 0)

            # Job A's media snapshot & AppSettings.media remain completely isolated
            self.assertEqual(job_a.media.bgm_volume_pct, 35)
            self.assertEqual(self.settings.media.bgm_volume_pct, 20)

    async def test_settings_crud_voices_preview_and_clone_upload(self) -> None:
        import json as _json
        import wave
        from unittest.mock import patch

        # 1. GET /api/settings masks Gemini key and reports folder counts
        r_get = await self.client.get("/api/settings")
        self.assertEqual(r_get.status, 200)
        s_data = await r_get.json()
        self.assertTrue(s_data["ai"]["has_gemini_api_key"])
        self.assertEqual(s_data["ai"]["gemini_api_key_masked"], "••••9876")
        self.assertNotIn("AIzaTestInitialKey9876", _json.dumps(s_data))
        self.assertEqual(s_data["media"]["stats"]["bg_video"]["count"], 1)
        self.assertEqual(s_data["media"]["stats"]["bgm"]["count"], 1)
        self.assertEqual(s_data["media"]["stats"]["sfx"]["count"], 2)
        self.assertNotIn("sub_fit", s_data["media"])
        self.assertIn("hw_platform", s_data["performance"])
        self.assertIn("hw_encoder_codec", s_data["performance"])

        # 2. PUT /api/settings validates bad payloads & VieNeu availability
        bad_voices = await self.client.put(
            "/api/settings",
            json={"voice": {"selected_voices": []}},
        )
        self.assertEqual(bad_voices.status, 400)

        bad_mode = await self.client.put(
            "/api/settings",
            json={"voice": {"voice_assign_mode": "round_robin"}},
        )
        self.assertEqual(bad_mode.status, 400)

        with patch("threadstudio.web.settings_service.TTSRouter.vieneu_installed", return_value=False):
            only_vieneu = await self.client.put(
                "/api/settings",
                json={"voice": {"selected_voices": ["vieneu:Ngọc Huyền"], "vieneu_endpoint": ""}},
            )
            self.assertEqual(only_vieneu.status, 400)

            mixed_vieneu = await self.client.put(
                "/api/settings",
                json={
                    "voice": {
                        "selected_voices": ["capcut:BV421_vivn_streaming", "vieneu:Ngọc Huyền"],
                        "vieneu_endpoint": "",
                    }
                },
            )
            self.assertEqual(mixed_vieneu.status, 200)
            self.assertEqual(
                (await mixed_vieneu.json())["voice"]["selected_voices"],
                ["capcut:BV421_vivn_streaming"],
            )

        # 3. PUT /api/settings persists changes, mutates live AppSettings, and rebuilds semaphores
        r_put = await self.client.put(
            "/api/settings",
            json={
                "ai": {"gemini_api_key": "AIzaUpdatedKey5432", "gemini_model": "gemini-3-flash-preview"},
                "voice": {
                    "selected_voices": ["edge:vi-VN-NamMinhNeural", "vieneu:Ngọc Huyền"],
                    "voice_assign_mode": "single",
                    "voice_speed": 1.15,
                    "vieneu_endpoint": "http://127.0.0.1:8000",
                    "vieneu_clone_ref_text": "Xin chào mọi người",
                },
                "media": {
                    "bgm_volume_pct": 15,
                    "sfx_volume_pct": 45,
                },
                "performance": {
                    "max_scrape_workers": 3,
                    "max_tts_workers": 6,
                    "prefer_nvenc": False,
                },
            },
        )
        self.assertEqual(r_put.status, 200)
        updated = await r_put.json()
        self.assertEqual(updated["ai"]["gemini_api_key_masked"], "••••5432")
        self.assertEqual(updated["ai"]["gemini_model"], "gemini-3-flash-preview")
        self.assertEqual(updated["voice"]["voice_assign_mode"], "single")
        self.assertEqual(updated["voice"]["voice_speed"], 1.15)
        self.assertTrue(updated["voice"]["vieneu_available"])
        self.assertIn("vieneu:Ngọc Huyền", updated["voice"]["selected_voices"])
        self.assertTrue(updated["media"]["sfx_enabled"])
        self.assertEqual(updated["media"]["sfx_volume_pct"], 45)
        self.assertEqual(self.settings.max_scrape_workers, 3)
        self.assertEqual(self.gen_manager._pipeline._scrape_sem._value, 3)
        self.assertEqual(self.gen_manager._pipeline._tts_sem._value, 6)

        # Verify persisted to settings.json on disk
        reloaded = AppSettings.load(self.settings_path)
        self.assertEqual(reloaded.gemini_api_key, "AIzaUpdatedKey5432")
        self.assertEqual(reloaded.voice_assign_mode, "single")
        self.assertEqual(reloaded.vieneu_endpoint, "http://127.0.0.1:8000")

        # 4. Upload clone reference sample (bad extension rejected, valid .wav saved)
        bad_form = FormData()
        bad_form.add_field("file", b"bad", filename="virus.exe", content_type="application/octet-stream")
        r_bad_up = await self.client.post("/api/settings/clone-sample", data=bad_form)
        self.assertEqual(r_bad_up.status, 400)

        good_form = FormData()
        good_form.add_field("file", b"RIFF0000WAVEfmt ", filename="my voice.wav", content_type="audio/wav")
        r_good_up = await self.client.post("/api/settings/clone-sample", data=good_form)
        self.assertEqual(r_good_up.status, 201)
        up_json = await r_good_up.json()
        self.assertTrue(Path(up_json["sample"]["path"]).is_file())
        self.assertEqual(self.settings.vieneu_clone_ref_audio, up_json["sample"]["path"])

        # 5. Clear Gemini key
        r_clr = await self.client.put("/api/settings", json={"ai": {"clear_gemini_api_key": True}})
        self.assertEqual(r_clr.status, 200)
        self.assertEqual(self.settings.gemini_api_key, "")

        # 6. Voices catalog & audition preview smart cache (hit on repeat, miss when text changes)
        r_voices = await self.client.get("/api/voices")
        self.assertEqual(r_voices.status, 200)
        v_list = (await r_voices.json())["voices"]
        self.assertTrue(any(v["full_id"] == "edge:vi-VN-HoaiMyNeural" for v in v_list))

        synth_calls: list[tuple[str, str]] = []

        def fake_synth(txt, vid, out_wav, **_kwargs):
            synth_calls.append((vid, txt))
            out_wav.parent.mkdir(parents=True, exist_ok=True)
            with wave.open(str(out_wav), "wb") as wf:
                wf.setnchannels(2)
                wf.setsampwidth(2)
                wf.setframerate(44100)
                wf.writeframes(b"\x01\x00\x01\x00" * 4410)
            return 0.1

        with patch("threadstudio.web.settings_service.TTSRouter.synthesize_single", side_effect=fake_synth):
            r_prev1 = await self.client.post(
                "/api/voices/preview",
                json={"text": "Xin chào test 1", "voice_id": "edge:vi-VN-HoaiMyNeural", "speed": 1.2},
            )
            self.assertEqual(r_prev1.status, 200)
            self.assertEqual(r_prev1.headers.get("X-Preview-Cache"), "miss")
            wav_bytes = await r_prev1.read()
            self.assertTrue(wav_bytes.startswith(b"RIFF"))

            # Same voice + same text + same speed -> cache hit, zero synthesize_single call!
            r_prev2 = await self.client.post(
                "/api/voices/preview",
                json={"text": "Xin chào test 1", "voice_id": "edge:vi-VN-HoaiMyNeural", "speed": 1.2},
            )
            self.assertEqual(r_prev2.status, 200)
            self.assertEqual(r_prev2.headers.get("X-Preview-Cache"), "hit")
            self.assertEqual(len(synth_calls), 1)

            # Changed text -> cache miss, regenerates!
            r_prev3 = await self.client.post(
                "/api/voices/preview",
                json={"text": "Câu thoại đã đổi mới", "voice_id": "edge:vi-VN-HoaiMyNeural", "speed": 1.2},
            )
            self.assertEqual(r_prev3.status, 200)
            self.assertEqual(r_prev3.headers.get("X-Preview-Cache"), "miss")
            self.assertEqual(len(synth_calls), 2)

    def test_hardware_encoder_resolution_for_darwin_and_windows(self) -> None:
        from unittest.mock import patch
        from threadstudio.render.ffmpeg_compositor import detect_hardware_encoder, resolve_video_encoder_args

        with (
            patch("threadstudio.render.ffmpeg_compositor.platform.system", return_value="Darwin"),
            patch("threadstudio.render.ffmpeg_compositor.videotoolbox_available", return_value=True),
        ):
            info_mac = detect_hardware_encoder()
            self.assertEqual(info_mac["platform"], "darwin")
            self.assertEqual(info_mac["codec"], "h264_videotoolbox")
            self.assertEqual(resolve_video_encoder_args(True)[1], "h264_videotoolbox")
            self.assertEqual(resolve_video_encoder_args(False)[1], "libx264")

        with (
            patch("threadstudio.render.ffmpeg_compositor.platform.system", return_value="Windows"),
            patch("threadstudio.render.ffmpeg_compositor.nvenc_available", return_value=True),
        ):
            info_win = detect_hardware_encoder()
            self.assertEqual(info_win["platform"], "windows")
            self.assertEqual(info_win["codec"], "h264_nvenc")
            self.assertEqual(resolve_video_encoder_args(True)[1], "h264_nvenc")
            self.assertEqual(resolve_video_encoder_args(False)[1], "libx264")


if __name__ == "__main__":
    unittest.main()
