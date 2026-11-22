"""Comprehensive unit & end-to-end FFmpeg tests for Web Threads V2."""
from __future__ import annotations

import math
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
import wave

from PIL import Image

from threadstudio.core.ffmpeg_utils import get_ffmpeg_cmd, probe_duration_safe
from threadstudio.core.models import LayoutConfig, VideoJob
from threadstudio.web.v2.card_renderer import render_thread_cards_v2
from threadstudio.web.v2.models import MediaAsset, ScrapedThread, TextChunk, ThreadNode, TimelineScript
from threadstudio.web.v2.pipeline_bridge import ensure_web_v2_script_step
from threadstudio.web.v2.ranking import rank_and_select_comments
from threadstudio.web.v2.scraper import resolve_thread_tree
from threadstudio.web.v2.script_compiler import (
    CompilerOptions,
    compile_timeline_script,
    validate_timeline_script,
)
from threadstudio.web.v2.timeline_renderer import render_timeline_video


def _write_test_wav(path: Path, duration_sec: float, freq_hz: float = 440.0) -> None:
    sample_rate = 22050
    n_samples = max(1, int(sample_rate * duration_sec))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n_samples):
            val = int(12000 * math.sin(2.0 * math.pi * freq_hz * i / sample_rate))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))


def _write_test_png(path: Path, width: int, height: int, color: tuple[int, int, int, int]) -> None:
    img = Image.new("RGBA", (width, height), color)
    img.save(str(path), format="PNG")


def _write_test_mp4(path: Path, duration_sec: float, color: str = "blue", with_audio: bool = True) -> None:
    cmd = [
        get_ffmpeg_cmd(),
        "-y",
        "-v", "error",
        "-f", "lavfi",
        "-i", f"color=c={color}:s=320x480:r=30:d={duration_sec:.2f}",
    ]
    if with_audio:
        cmd.extend([
            "-f", "lavfi",
            "-i", f"sine=frequency=520:duration={duration_sec:.2f}",
            "-c:a", "aac",
            "-b:a", "96k",
        ])
    cmd.extend([
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-pix_fmt", "yuv420p",
        "-shortest",
        str(path),
    ])
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        raise RuntimeError(f"Failed generating synthetic test mp4: {res.stderr}")


class TestWebThreadsV2(unittest.TestCase):
    def test_ranking_three_parts_and_max_comments_cap(self) -> None:
        root = ThreadNode(node_id="root", role="root", username="alice", is_author=True, raw_text="Main post", likes=1000)

        r1 = ThreadNode(node_id="r1", role="reply", username="alice", raw_text="Author reply inside c1", likes=5)
        r2 = ThreadNode(node_id="r2", role="reply", username="bob", raw_text="Second reply inside c1", likes=2)

        raw_comments = [
            ThreadNode(node_id="x1", role="comment", username="charlie", raw_text="Low likes comment", likes=9),
            ThreadNode(node_id="x2", role="comment", username="spammer", raw_text="Mua ngay shopee.vn/abc", likes=500),
            ThreadNode(node_id="x3", role="comment", username="dave", raw_text="Good comment 120", likes=120, children=[r1, r2]),
            ThreadNode(node_id="x4", role="comment", username="alice", raw_text="Author part 2 (low likes kept!)", likes=3),
            ThreadNode(node_id="x5", role="comment", username="eve", raw_text="Top viral comment 300", likes=300),
            ThreadNode(node_id="x6", role="comment", username="alice", raw_text="Author part 3 (order preserved)", likes=1),
            ThreadNode(node_id="x7", role="comment", username="frank", raw_text="Nice comment 50", likes=50),
        ]

        author_cmts, top_cmts = rank_and_select_comments(root, raw_comments, max_comments=4)

        # Part II: author comments first, original order, NOT filtered by likes < 10
        self.assertEqual([c.raw_text for c in author_cmts], [
            "Author part 2 (low likes kept!)",
            "Author part 3 (order preserved)",
        ])
        # Part III: likes >= 10, no spam, sorted desc by likes, capped so total (II + III) == 4
        self.assertEqual([c.raw_text for c in top_cmts], [
            "Top viral comment 300",
            "Good comment 120",
        ])
        # Nested replies preserved in original order (never flattened)
        dave_cmt = top_cmts[1]
        self.assertEqual(len(dave_cmt.children), 2)
        self.assertTrue(dave_cmt.children[0].is_author)
        self.assertEqual(dave_cmt.children[0].raw_text, "Author reply inside c1")
        self.assertEqual(dave_cmt.children[1].raw_text, "Second reply inside c1")

        # Absolute cap when author comments exceed max_comments
        a_only, t_only = rank_and_select_comments(root, raw_comments, max_comments=1)
        self.assertEqual(len(a_only), 1)
        self.assertEqual(len(t_only), 0)

        # comment_mode filter layer: author_only & top_likes_no_author
        a_mode, t_mode = rank_and_select_comments(root, raw_comments, comment_mode="author_only", max_comments=8)
        self.assertEqual(len(a_mode), 2)
        self.assertEqual(len(t_mode), 0)

        a_no, t_no = rank_and_select_comments(root, raw_comments, comment_mode="top_likes_no_author", max_comments=8)
        self.assertEqual(len(a_no), 0)
        self.assertEqual([c.likes for c in t_no], [300, 120, 50])

    def test_resolve_thread_tree_preserves_hierarchy_and_media(self) -> None:
        ssr_payload = [
            {
                "containing_thread": {
                    "thread_items": [
                        {
                            "post": {
                                "pk": "100",
                                "code": "ROOTCODE",
                                "user": {"username": "tacgia"},
                                "caption": {"text": "Bài gốc có ảnh và video"},
                                "like_count": 500,
                                "carousel_media": [
                                    {"image_versions2": {"candidates": [{"url": "https://cdn.test/p1.jpg", "width": 800, "height": 800}]}},
                                    {"video_versions": [{"url": "https://cdn.test/v1.mp4", "width": 720, "height": 1280}], "video_duration": 4.2},
                                ],
                                "text_post_app_info": {
                                    "is_reply": False,
                                    "audio": {"audio_src": "https://cdn.test/voice.m4a", "duration_in_ms": 3100},
                                },
                            }
                        },
                        {
                            "post": {
                                "pk": "101",
                                "code": "AUTH2",
                                "user": {"username": "tacgia"},
                                "caption": {"text": "Tác giả kể tiếp phần 2"},
                                "like_count": 4,
                                "text_post_app_info": {"is_reply": True},
                            }
                        },
                    ]
                },
                "reply_threads": [
                    {
                        "thread_items": [
                            {
                                "post": {
                                    "pk": "200",
                                    "code": "CMT1",
                                    "user": {"username": "nguyethakim"},
                                    "caption": {"text": "Comment cha cực hay"},
                                    "like_count": 2000,
                                    "text_post_app_info": {"is_reply": True},
                                }
                            },
                            {
                                "post": {
                                    "pk": "201",
                                    "code": "REP1",
                                    "user": {"username": "tacgia"},
                                    "caption": {"text": "Reply 1 của tác giả"},
                                    "like_count": 300,
                                    "text_post_app_info": {"is_reply": True},
                                }
                            },
                            {
                                "post": {
                                    "pk": "202",
                                    "code": "REP2",
                                    "user": {"username": "vien.vanvien"},
                                    "caption": {"text": "Reply 2 phía dưới"},
                                    "like_count": 11,
                                    "text_post_app_info": {"is_reply": True},
                                }
                            },
                        ]
                    }
                ],
            }
        ]

        root, raw_comments = resolve_thread_tree(
            ssr_payload,
            [],
            final_url="https://www.threads.com/@tacgia/post/ROOTCODE",
        )
        self.assertEqual(root.username, "tacgia")
        self.assertEqual([m.kind for m in root.media], ["image", "video", "audio"])
        self.assertEqual(len(raw_comments), 2)
        self.assertEqual(raw_comments[0].username, "tacgia")
        self.assertEqual(raw_comments[1].username, "nguyethakim")
        self.assertEqual([r.username for r in raw_comments[1].children], ["tacgia", "vien.vanvien"])

    def test_resolve_modern_direct_replies_author_reply_stays_nested(self) -> None:
        """Verify Threads `direct_replies.edges[*].node.posts.edges` keeps author's reply nested under commenter."""
        modern_ssr = [
            {
                "data": {
                    "media": {
                        "pk": "900",
                        "code": "DaJ0zHpgSpE",
                        "user": {"username": "trucngan5878"},
                        "caption": {"text": "Topic kể câu chuyện"},
                        "like_count": 471,
                        "text_post_app_info": {
                            "is_reply": False,
                            "direct_replies": {
                                "edges": [
                                    {
                                        "node": {
                                            "posts": {
                                                "edges": [
                                                    {
                                                        "node": {
                                                            "pk": "901",
                                                            "user": {"username": "khanhngoc1129"},
                                                            "caption": {"text": "Anh hai đi chơi với bạn"},
                                                            "like_count": 110,
                                                            "text_post_app_info": {
                                                                "is_reply": True,
                                                                "reply_to_post_id": "900",
                                                                "reply_to_author": {"username": "trucngan5878"},
                                                                "reply_level": 1,
                                                            },
                                                        }
                                                    },
                                                    {
                                                        "node": {
                                                            "pk": "902",
                                                            "user": {"username": "trucngan5878"},
                                                            "caption": {"text": ""},
                                                            "like_count": 32,
                                                            "image_versions2": {"candidates": [{"url": "https://cdn.test/baby.webp"}]},
                                                            "text_post_app_info": {
                                                                "is_reply": True,
                                                                "reply_to_post_id": "901",
                                                                "reply_to_author": {"username": "khanhngoc1129"},
                                                                "reply_level": 2,
                                                            },
                                                        }
                                                    },
                                                ]
                                            }
                                        }
                                    }
                                ]
                            },
                        },
                    }
                }
            }
        ]

        root, raw_cmts = resolve_thread_tree(
            modern_ssr,
            [],
            final_url="https://www.threads.com/@trucngan5878/post/DaJ0zHpgSpE",
        )
        auth_cmts, top_cmts = rank_and_select_comments(root, raw_cmts, max_comments=8)
        self.assertEqual(len(auth_cmts), 0)
        self.assertEqual(len(top_cmts), 1)
        self.assertEqual(top_cmts[0].username, "khanhngoc1129")
        self.assertEqual(len(top_cmts[0].children), 1)
        self.assertEqual(top_cmts[0].children[0].username, "trucngan5878")
        self.assertTrue(top_cmts[0].children[0].is_author)
        self.assertEqual(top_cmts[0].children[0].role, "reply")

    def test_carousel_media_slides_never_duplicate_as_author_comments(self) -> None:
        """Carousel sub-items carry `pk`, `user`, `caption: None`; _walk must never treat them as separate posts."""
        ssr = [
            {
                "data": {
                    "media": {
                        "pk": "4035341719306847097",
                        "code": "DgAaenemUN5",
                        "user": {"username": "annetiidote"},
                        "caption": {"text": "Gấp đôi Siwan thì sao?"},
                        "like_count": 1589,
                        "carousel_media": [
                            {
                                "pk": "4035336779716313439",
                                "user": {"username": "annetiidote"},
                                "caption": None,
                                "video_versions": [{"url": "https://cdn.test/v1.mp4", "width": 716, "height": 874}],
                                "video_duration": 35.1,
                            },
                            {
                                "pk": "4035330738173109867",
                                "user": {"username": "annetiidote"},
                                "caption": None,
                                "image_versions2": {"candidates": [{"url": "https://cdn.test/img1.webp", "width": 1200, "height": 1200}]},
                            },
                            {
                                "pk": "4035330728655257247",
                                "user": {"username": "annetiidote"},
                                "caption": None,
                                "image_versions2": {"candidates": [{"url": "https://cdn.test/img2.webp", "width": 1200, "height": 1800}]},
                            },
                        ],
                        "text_post_app_info": {
                            "is_reply": False,
                            "direct_replies": {"edges": []},
                        },
                    }
                }
            }
        ]
        root, raw_cmts = resolve_thread_tree(
            ssr,
            [],
            final_url="https://www.threads.com/@annetiidote/post/DgAaenemUN5",
        )
        auth_cmts, top_cmts = rank_and_select_comments(root, raw_cmts, max_comments=8)
        self.assertEqual([m.kind for m in root.media], ["video", "image", "image"])
        self.assertEqual(len(raw_cmts), 0)
        self.assertEqual(len(auth_cmts), 0)
        self.assertEqual(len(top_cmts), 0)

    def test_card_renderer_v2_and_55_percent_sentence_chunking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cards_dir = Path(tmp) / "cards"
            long_reply_text = " ".join(
                [f"Đây là câu số {i} rất dài để kiểm tra tính năng tự động cắt theo câu khi vượt quá 55 phần trăm chiều cao màn hình." for i in range(1, 28)]
            )
            root = ThreadNode(node_id="root", role="root", username="author_user", is_author=True, raw_text="Bài gốc ngắn gọn.", likes=500)
            rep1 = ThreadNode(node_id="cmt_01_r01", role="reply", username="author_user", is_author=True, raw_text=long_reply_text, likes=300)
            cmt1 = ThreadNode(node_id="cmt_01", role="comment", username="viewer_01", raw_text="Bình luận cha có phản hồi dài.", likes=2000, children=[rep1])

            thread = ScrapedThread(slug="test_chunk", source_url="", root=root, top_comments=[cmt1])
            layout = LayoutConfig(card_theme="dark", card_scale_pct=108.0)

            render_thread_cards_v2(thread, layout, cards_dir)

            self.assertEqual(len(root.chunks), 1)
            self.assertTrue(Path(root.chunks[0].card_png_path).is_file())
            self.assertEqual(len(cmt1.chunks), 1)
            self.assertTrue(Path(cmt1.chunks[0].card_png_path).is_file())

            # Long reply MUST be split into >= 2 sentence chunks, each <= 55% canvas height
            self.assertGreaterEqual(len(rep1.chunks), 2)
            display_card_w = 1080 * 0.88
            max_display_h = 1920 * 0.55
            for ch in rep1.chunks:
                self.assertTrue(Path(ch.card_png_path).is_file())
                scaled_h = ch.card_h * (display_card_w / float(ch.card_w))
                self.assertLessEqual(scaled_h, max_display_h + 2.0)

    def test_script_compiler_exact_user_scenario(self) -> None:
        """Verify the exact scenario:
        Post (1 img, 1 vid) + C1 (1 img, 1 vid + R1.1 [1 img], R1.2 [1 vid]) + C2 (3 imgs) + C3 (2 vids).
        """
        def _mk_chunk(cid: str, dur: float, h: int = 260) -> list[TextChunk]:
            return [TextChunk(chunk_id=cid, raw_text=cid, card_png_path=f"/fake/{cid}.png", card_w=920, card_h=h, audio_path=f"/fake/{cid}.wav", audio_duration_sec=dur)]

        root = ThreadNode(
            node_id="root", role="root", username="author", is_author=True, raw_text="Post",
            media=[
                MediaAsset(kind="image", local_path="/fake/p_img1.jpg"),
                MediaAsset(kind="video", local_path="/fake/p_vid1.mp4", duration_sec=4.0),
            ],
            chunks=_mk_chunk("root", 3.0),
        )
        r11 = ThreadNode(
            node_id="cmt_01_r01", role="reply", username="u1", raw_text="R1.1",
            media=[MediaAsset(kind="image", local_path="/fake/r11_img1.jpg")],
            chunks=_mk_chunk("cmt_01_r01", 2.5, h=180),
        )
        r12 = ThreadNode(
            node_id="cmt_01_r02", role="reply", username="u2", raw_text="R1.2",
            media=[MediaAsset(kind="video", local_path="/fake/r12_vid1.mp4", duration_sec=4.0)],
            chunks=_mk_chunk("cmt_01_r02", 2.5, h=180),
        )
        c1 = ThreadNode(
            node_id="cmt_01", role="comment", username="c1", raw_text="C1",
            media=[
                MediaAsset(kind="image", local_path="/fake/c1_img1.jpg"),
                MediaAsset(kind="video", local_path="/fake/c1_vid1.mp4", duration_sec=4.0),
            ],
            children=[r11, r12],
            chunks=_mk_chunk("cmt_01", 3.0, h=220),
        )
        c2 = ThreadNode(
            node_id="cmt_02", role="comment", username="c2", raw_text="C2",
            media=[
                MediaAsset(kind="image", local_path="/fake/c2_img1.jpg"),
                MediaAsset(kind="image", local_path="/fake/c2_img2.jpg"),
                MediaAsset(kind="image", local_path="/fake/c2_img3.jpg"),
            ],
            chunks=_mk_chunk("cmt_02", 3.0, h=220),
        )
        c3 = ThreadNode(
            node_id="cmt_03", role="comment", username="c3", raw_text="C3",
            media=[
                MediaAsset(kind="video", local_path="/fake/c3_vid1.mp4", duration_sec=4.0),
                MediaAsset(kind="video", local_path="/fake/c3_vid2.mp4", duration_sec=25.0),  # Verify NO cap!
            ],
            chunks=_mk_chunk("cmt_03", 3.0, h=220),
        )

        thread = ScrapedThread(slug="scenario", source_url="", root=root, top_comments=[c1, c2, c3])
        opts = CompilerOptions(
            layout=LayoutConfig(sub_enabled=True, sub_auto_adjust=True),
            fallback_sub_video_enabled=True,
            fallback_sub_video_path="/fake/meme.mp4",
            bg_video_path="/fake/bg.mp4",
            bgm_path="/fake/bgm.mp3",
            bgm_volume=0.2,
            sfx_path="/fake/sfx.wav",
            sfx_volume=0.4,
            sfx_duration_sec=0.4,
        )
        script = compile_timeline_script(thread, opts)
        validate_timeline_script(script, check_files_exist=False)

        # Total duration matches exact calculation (45.8s + 20s extra for the 25s uncapped video = 65.8s)
        self.assertAlmostEqual(script.total_duration, 65.8, places=2)

        # Showcase 75% items MUST appear AFTER all card items in the flat array (so they overlay cards)
        card_indices = [i for i, it in enumerate(script.items) if it.tag.startswith("card:")]
        showcase_indices = [i for i, it in enumerate(script.items) if it.tag.startswith("showcase:")]
        self.assertTrue(card_indices and showcase_indices)
        self.assertGreater(min(showcase_indices), max(card_indices))

        # Verify 25s video plays full uncapped duration with volume=1.0 and height == 75% of 1920 (1440px)
        c3_vid2 = next(it for it in script.items if it.src == "/fake/c3_vid2.mp4")
        self.assertAlmostEqual(c3_vid2.duration, 25.0, places=2)
        self.assertEqual(c3_vid2.volume, 1.0)
        self.assertEqual(c3_vid2.height, 1440)

        # Verify NO video overlaps TTS of its own node
        tts_items = [it for it in script.items if it.tag.startswith("tts:")]
        showcase_vids = [it for it in script.items if it.kind == "video" and it.tag.startswith("showcase:")]
        for vid in showcase_vids:
            for tts in tts_items:
                overlap = min(vid.end_time, tts.end_time) - max(vid.start_time, tts.start_time)
                self.assertLessEqual(overlap, 1e-6, f"Video {vid.tag} overlapped TTS {tts.tag}")

        # Verify fallback meme sub-video appears for R1.2 and C3 with loop=True, volume=0.0
        fb_items = [it for it in script.items if it.tag.startswith("fallback_sub:")]
        self.assertEqual({it.tag for it in fb_items}, {"fallback_sub:cmt_01_r02", "fallback_sub:cmt_03"})
        for fb in fb_items:
            self.assertTrue(fb.loop)
            self.assertEqual(fb.volume, 0.0)

        # Verify fallback meme sub-video rotates across diverse videos when multiple paths provided
        opts_multi_fb = CompilerOptions(
            layout=LayoutConfig(sub_enabled=True, sub_auto_adjust=True),
            fallback_sub_video_enabled=True,
            fallback_sub_video_paths=("/fake/meme_a.mp4", "/fake/meme_b.mp4", "/fake/meme_c.mp4"),
            sfx_volume=0.0,
        )
        script_multi = compile_timeline_script(thread, opts_multi_fb)
        fb_srcs = [it.src for it in script_multi.items if it.tag.startswith("fallback_sub:")]
        self.assertEqual(fb_srcs, ["/fake/meme_a.mp4", "/fake/meme_b.mp4"])

        # Verify disabling fallback checkbox & setting sfx_volume=0 removes both cleanly
        opts_no_sfx_no_fb = CompilerOptions(
            layout=LayoutConfig(sub_enabled=False, sub_auto_adjust=True),
            fallback_sub_video_enabled=False,
            fallback_sub_video_path="/fake/meme.mp4",
            sfx_path="/fake/sfx.wav",
            sfx_volume=0.0,
            sfx_duration_sec=0.4,
        )
        script2 = compile_timeline_script(thread, opts_no_sfx_no_fb)
        validate_timeline_script(script2, check_files_exist=False)
        self.assertEqual([it for it in script2.items if it.tag.startswith("sfx:")], [])
        self.assertEqual([it for it in script2.items if it.tag.startswith("fallback_sub:")], [])

    def test_55_percent_reply_overflow_hides_previous_reply(self) -> None:
        def _mk_chunk(cid: str, h: int) -> list[TextChunk]:
            return [TextChunk(chunk_id=cid, raw_text=cid, card_png_path=f"/fake/{cid}.png", card_w=920, card_h=h, audio_path=f"/fake/{cid}.wav", audio_duration_sec=2.0)]

        root = ThreadNode(node_id="root", role="root", username="a", is_author=True, raw_text="R", chunks=_mk_chunk("root", 300))
        r1 = ThreadNode(node_id="cmt_01_r01", role="reply", username="u1", raw_text="R1", chunks=_mk_chunk("cmt_01_r01", 450))
        r2 = ThreadNode(node_id="cmt_01_r02", role="reply", username="u2", raw_text="R2", chunks=_mk_chunk("cmt_01_r02", 450))
        c1 = ThreadNode(node_id="cmt_01", role="comment", username="c1", raw_text="C1", children=[r1, r2], chunks=_mk_chunk("cmt_01", 450))
        thread = ScrapedThread(slug="overflow", source_url="", root=root, top_comments=[c1])

        script = compile_timeline_script(thread, CompilerOptions(layout=LayoutConfig(card_scale_pct=108.0)))
        card_c1 = next(it for it in script.items if it.tag == "card:cmt_01")
        card_r1 = next(it for it in script.items if it.tag == "card:cmt_01_r01")
        card_r2 = next(it for it in script.items if it.tag == "card:cmt_01_r02")

        # R1 must end when R2 starts (hidden to reclaim 55% card zone) and R2 moves upward
        self.assertLessEqual(card_r1.end_time, card_r2.start_time + 1e-3)
        self.assertLessEqual(int(card_r2.y or 0) + int(card_r2.height or 0), int(card_c1.y or 0) + int(1920 * 0.55) + 4)

    def test_minimum_node_display_duration_1_5s_plus_sfx(self) -> None:
        """Image-only (no TTS) and ultra-short TTS comments must hold at least 1.5s + SFX without stretching WAV."""
        root = ThreadNode(
            node_id="root", role="root", username="a", is_author=True, raw_text="Post",
            chunks=[TextChunk(chunk_id="root", raw_text="Post", card_png_path="/fake/r.png", card_w=920, card_h=240, audio_path="/fake/r.wav", audio_duration_sec=2.0)],
        )
        c_img_only = ThreadNode(
            node_id="cmt_01", role="comment", username="u1", raw_text="",
            media=[MediaAsset(kind="image", local_path="/fake/img1.jpg")],
            chunks=[TextChunk(chunk_id="cmt_01", raw_text="", card_png_path="/fake/c1.png", card_w=920, card_h=194, audio_path="", audio_duration_sec=0.3)],
        )
        c_short_tts = ThreadNode(
            node_id="cmt_02", role="comment", username="u2", raw_text="Ờm...",
            media=[MediaAsset(kind="image", local_path="/fake/img2.jpg")],
            chunks=[TextChunk(chunk_id="cmt_02", raw_text="Ờm...", card_png_path="/fake/c2.png", card_w=920, card_h=238, audio_path="/fake/c2.wav", audio_duration_sec=0.42)],
        )
        thread = ScrapedThread(slug="min_dur", source_url="", root=root, top_comments=[c_img_only, c_short_tts])
        script = compile_timeline_script(
            thread,
            CompilerOptions(
                layout=LayoutConfig(),
                sfx_pool=(("/fake/pop.wav", 0.4),),
                sfx_volume=0.4,
            ),
        )
        validate_timeline_script(script, check_files_exist=False)

        # cmt_01 (image-only, no TTS): card & image hold 1.5s + 0.4s SFX = 1.9s
        card_c1 = next(it for it in script.items if it.tag == "card:cmt_01")
        img_c1 = next(it for it in script.items if it.tag == "autofit:cmt_01:img_0")
        self.assertAlmostEqual(card_c1.duration, 1.9, places=2)
        self.assertAlmostEqual(img_c1.duration, 1.9, places=2)

        # cmt_02 (0.42s TTS): audio stays 0.42s (not stretched!), card & image hold full 1.5s
        tts_c2 = next(it for it in script.items if it.tag == "tts:cmt_02")
        card_c2 = next(it for it in script.items if it.tag == "card:cmt_02")
        img_c2 = next(it for it in script.items if it.tag == "autofit:cmt_02:img_0")
        self.assertAlmostEqual(tts_c2.duration, 0.42, places=2)
        self.assertAlmostEqual(card_c2.duration, 1.5, places=2)
        self.assertAlmostEqual(img_c2.duration, 1.5, places=2)

    def test_queue_step_insertion_after_tts(self) -> None:
        job = VideoJob(source_url="https://www.threads.com/@test/post/ABC")
        job.init_pipeline_steps()
        ensure_web_v2_script_step(job)
        keys = [s["key"] for s in job.steps]
        self.assertEqual(keys.index("script"), keys.index("tts") + 1)
        self.assertEqual(keys.index("render"), keys.index("script") + 1)

    def test_end_to_end_ffmpeg_timeline_render(self) -> None:
        """Generate real PNGs, WAVs, MP4s -> compile timeline_script.json -> render real MP4 via FFmpeg."""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            bg_mp4 = work / "bg.mp4"
            meme_mp4 = work / "meme.mp4"
            post_vid = work / "post_vid.mp4"
            post_img = work / "post_img.png"
            bgm_wav = work / "bgm.wav"
            sfx_wav = work / "sfx.wav"
            root_tts = work / "root_tts.wav"
            c1_tts = work / "c1_tts.wav"
            r1_tts = work / "r1_tts.wav"

            _write_test_mp4(bg_mp4, 1.5, color="black", with_audio=False)
            _write_test_mp4(meme_mp4, 1.0, color="darkgreen", with_audio=False)
            _write_test_mp4(post_vid, 1.5, color="navy", with_audio=True)
            _write_test_png(post_img, 600, 400, (220, 80, 60, 255))
            _write_test_wav(bgm_wav, 2.0, freq_hz=220.0)
            _write_test_wav(sfx_wav, 0.3, freq_hz=880.0)
            _write_test_wav(root_tts, 1.2, freq_hz=330.0)
            _write_test_wav(c1_tts, 1.0, freq_hz=390.0)
            _write_test_wav(r1_tts, 1.0, freq_hz=450.0)

            root = ThreadNode(
                node_id="root", role="root", username="tacgia", is_author=True,
                raw_text="Bài gốc kiểm thử render FFmpeg V2.", likes=1500,
                media=[
                    MediaAsset(kind="image", local_path=str(post_img)),
                    MediaAsset(kind="video", local_path=str(post_vid), duration_sec=1.5),
                ],
            )
            rep1 = ThreadNode(
                node_id="cmt_01_r01", role="reply", username="tacgia", is_author=True,
                raw_text="Phản hồi của tác giả ngay bên dưới bình luận.", likes=88,
            )
            cmt1 = ThreadNode(
                node_id="cmt_01", role="comment", username="ban_doc",
                raw_text="Bình luận đầu tiên có phản hồi!", likes=420,
                children=[rep1],
            )
            thread = ScrapedThread(slug="e2e_v2", source_url="", root=root, top_comments=[cmt1])
            layout = LayoutConfig(card_theme="dark", sub_enabled=True, sub_auto_adjust=True, sub_radius_px=24)

            render_thread_cards_v2(thread, layout, work / "cards")
            root.chunks[0].audio_path = str(root_tts)
            root.chunks[0].audio_duration_sec = 1.2
            cmt1.chunks[0].audio_path = str(c1_tts)
            cmt1.chunks[0].audio_duration_sec = 1.0
            rep1.chunks[0].audio_path = str(r1_tts)
            rep1.chunks[0].audio_duration_sec = 1.0

            script = compile_timeline_script(
                thread,
                CompilerOptions(
                    layout=layout,
                    fallback_sub_video_enabled=True,
                    fallback_sub_video_path=str(meme_mp4),
                    bg_video_path=str(bg_mp4),
                    bgm_path=str(bgm_wav),
                    bgm_volume=0.15,
                    sfx_path=str(sfx_wav),
                    sfx_volume=0.4,
                    sfx_duration_sec=0.3,
                ),
            )
            validate_timeline_script(script, check_files_exist=True)
            script_path = work / "timeline_script.json"
            script.save_json(script_path)

            reloaded = TimelineScript.load_json(script_path)
            out_mp4 = work / "final_v2.mp4"
            render_timeline_video(reloaded, out_mp4, work_dir=work, prefer_nvenc=False)

            self.assertTrue(out_mp4.is_file())
            self.assertGreater(out_mp4.stat().st_size, 10_000)

            # Verify resolution & audio stream via ffprobe
            ffprobe_bin = shutil.which("ffprobe") or "ffprobe"
            probe = subprocess.run(
                [
                    ffprobe_bin, "-v", "error",
                    "-show_entries", "stream=codec_type,width,height",
                    "-of", "default=noprint_wrappers=1",
                    str(out_mp4),
                ],
                capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(probe.returncode, 0)
            self.assertIn("width=1080", probe.stdout)
            self.assertIn("height=1920", probe.stdout)
            self.assertIn("codec_type=audio", probe.stdout)

            out_dur = probe_duration_safe(out_mp4)
            self.assertAlmostEqual(out_dur, reloaded.total_duration, delta=0.35)


if __name__ == "__main__":
    unittest.main()
