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
from threadstudio.services.channel_store import ChannelStore, SocialChannel
from threadstudio.services.publisher import PublishChannelResult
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

        self.upload_store = UploadStore(
            upload_dir=root / "web_uploads",
            output_dir=root / "output",
        )

        self._call_count = 0
        self._last_thumbnail_path = None

        def fake_publish(channels, request, *, max_workers=2, on_log=None):
            self._call_count += 1
            self._last_thumbnail_path = request.thumbnail_path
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

        return create_app(
            settings=AppSettings(),
            channel_store=self.channel_store,
            upload_store=self.upload_store,
            job_manager=self.job_manager,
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

        # 6. Retry failed channels -> only TikTok runs and succeeds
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
        self.assertEqual(len(retry_job["channels"]), 1)
        self.assertEqual(retry_job["channels"][0]["platform"], "tiktok")
        self.assertEqual(retry_job["channels"][0]["status"], "success")


if __name__ == "__main__":
    unittest.main()
