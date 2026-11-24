#!/usr/bin/env python3
"""
Reusable HyperFrames Threads Story Video Builder (100% Local).

Usage:
  python3 templates/threads-video/build_episode.py path/to/episode.json

Reads episode.json, casts consistent random voices per user/character via
http://127.0.0.1:8081/api/v1/tts/voices + /api/v1/tts/synthesize, prepares
all assets (looped bg-video, bgm, sfx, meme-videos, avatars, cropped media),
and generates a complete HyperFrames 1080x1920 @ 30fps project ready for
`hyperframes snapshot` and `hyperframes render`.
"""

import json
import os
import random
import re
import shutil
import subprocess
import sys
import urllib.request

API_BASE = os.environ.get("THREADS_LOCAL_API", "http://127.0.0.1:8081")
CLI_SCRIPT = ".agents/skills/hyperframes/scripts/plugin-cli.mjs"
CLI_VERSION = "0.9.80"
PROJECTS_ROOT = "threads"

# Official Threads outline SVG icons
SVG_HEART = '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"/></svg>'
SVG_COMMENT = '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg>'
SVG_REPOST = '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="17 1 21 5 17 9"/><path d="M3 11V9a4 4 0 0 1 4-4h14"/><polyline points="7 23 3 19 7 15"/><path d="M21 13v2a4 4 0 0 1-4 4H3"/></svg>'
SVG_SHARE = '<svg width="23" height="23" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>'
SVG_BOOKMARK = '<svg width="23" height="23" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>'
SVG_DOTS = '<svg width="22" height="22" viewBox="0 0 24 24" fill="currentColor"><circle cx="5" cy="12" r="1.7"/><circle cx="12" cy="12" r="1.7"/><circle cx="19" cy="12" r="1.7"/></svg>'
SVG_DEFAULT_AVATAR = '<svg viewBox="0 0 40 40" width="100%" height="100%"><circle cx="20" cy="20" r="20" fill="#e5e5e5"/><circle cx="20" cy="15.5" r="6.5" fill="#9a9a9a"/><path d="M8.5 34.5 C9.5 27.5 14 24.5 20 24.5 C26 24.5 30.5 27.5 31.5 34.5" fill="#9a9a9a"/></svg>'

# Whitelist of allowed voices (strictly limited to selected voices)
NATURAL_VOICE_POOL = [
    "capcut:BV421_vivn_streaming",          # Nhỏ Ngọt Ngào
    "capcut:vi_female_huong",               # Giọng Nữ Phổ Thông
    "capcut:BV074_streaming_dsp",           # Giọng Bé
    "capcut:BV074_streaming",               # Cô Gái Hoạt Ngôn
    "capcut:BV075_streaming_vibrato_dsp",   # Việt Méo
    "capcut:BV562_streaming",               # Mai
    "capcut:BV075_streaming",               # Thanh Niên Tự Tin
    "capcut:BV560_streaming",               # Alex Đại Đế
    "edge:vi-VN-NamMinhNeural",              # Nam Minh — Nam Miền Bắc
]

BASE_CSS = """
    * { box-sizing: border-box; margin: 0; padding: 0; }
    #root {
      position: absolute; inset: 0;
      font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
      color: #f3f5f7;
    }
    .stage {
      position: absolute; left: 110px; top: 0; bottom: 0; width: 860px;
      display: flex; flex-direction: column; justify-content: center;
      padding-bottom: 580px; gap: 16px;
    }
    .t-card {
      background: #181818; border: 1px solid #2c2c2e; border-radius: 22px;
      box-shadow: 0 22px 60px rgba(0, 0, 0, 0.72); overflow: hidden;
    }
    .t-row { padding: 20px 24px; }
    .t-main-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; }
    .t-user-left { display: flex; align-items: center; gap: 14px; }
    .av-wrap { position: relative; flex-shrink: 0; }
    .av-circle {
      width: 100%; height: 100%; border-radius: 50%; overflow: hidden;
      background: #2a2a2a; border: 1px solid rgba(255,255,255,0.08);
    }
    .av-circle img { width: 100%; height: 100%; object-fit: cover; display: block; }
    .plus-badge {
      position: absolute; right: -3px; bottom: -3px;
      width: 22px; height: 22px; border-radius: 50%;
      background: #ffffff; color: #101010; border: 2.5px solid #181818;
      display: flex; align-items: center; justify-content: center;
      font-size: 16px; font-weight: 800; line-height: 1;
    }
    .t-meta { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
    .t-handle { font-size: 24px; font-weight: 600; color: #f3f5f7; letter-spacing: -0.01em; }
    .t-author-pill {
      font-size: 18px; font-weight: 600; color: #3897f0;
      background: rgba(56, 151, 240, 0.16); padding: 3px 11px; border-radius: 999px;
    }
    .t-right-meta { display: flex; align-items: center; gap: 14px; color: #777777; }
    .liked-by-author { display: inline-flex; align-items: center; position: relative; height: 28px; padding-right: 4px; }
    .lba-heart { font-size: 19px; color: #ff3040; z-index: 2; margin-right: -6px; text-shadow: 0 0 3px #181818; }
    .lba-av { width: 24px; height: 24px; border-radius: 50%; object-fit: cover; border: 1.5px solid #181818; }
    .t-body { font-size: 29px; line-height: 1.4; font-weight: 400; color: #f3f5f7; }
    .t-body .seg { display: inline; }
    .act-bar {
      display: flex; align-items: center; gap: 26px; margin-top: 14px;
      color: #a8a8a8; font-size: 21px; font-weight: 400;
    }
    .act { display: inline-flex; align-items: center; gap: 7px; }
    .t-cmt-grid { display: grid; grid-template-columns: 54px 1fr; column-gap: 16px; }
    .t-col-left { display: flex; flex-direction: column; align-items: center; }
    .t-col-right { min-width: 0; }
    .t-cmt-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 6px; }
    .t-thread-wrap { position: relative; padding: 20px 24px; }
    .t-parent-row { display: grid; grid-template-columns: 50px 1fr; column-gap: 14px; position: relative; }
    .t-curve-line {
      position: absolute; left: 24px; top: 56px; bottom: -36px; width: 24px;
      border-left: 2.5px solid #363636; border-bottom: 2.5px solid #363636;
      border-bottom-left-radius: 16px; pointer-events: none;
    }
    .t-child-row { display: grid; grid-template-columns: 46px 1fr; column-gap: 14px; margin-left: 48px; margin-top: 16px; }
    .embed-img {
      margin-top: 12px; border-radius: 16px; overflow: hidden;
      border: 1px solid #2f2f32; background: #141416; display: inline-block; position: relative;
    }
    .embed-img img { display: block; object-fit: cover; }
"""


def probe_video_info(path):
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height:format=duration",
            "-of", "json", path,
        ],
        text=True,
    )
    data = json.loads(out)
    st = data["streams"][0]
    dur = float(data.get("format", {}).get("duration", 2.5) or 2.5)
    return int(st["width"]), int(st["height"]), dur


def probe_image_size(path):
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height",
            "-of", "json", path,
        ],
        text=True,
    )
    data = json.loads(out)
    st = data["streams"][0]
    return int(st["width"]), int(st["height"])


def parse_bbox(bbox):
    """Parse bbox as [x, y, w, h] in 0..100 percent (supports 0..1 normalized or dict x/y/w/h or x1/y1/x2/y2)."""
    if isinstance(bbox, dict):
        if "x1" in bbox and "x2" in bbox:
            x = float(bbox["x1"])
            y = float(bbox["y1"])
            w = float(bbox["x2"]) - x
            h = float(bbox["y2"]) - y
        else:
            x = float(bbox["x"])
            y = float(bbox["y"])
            w = float(bbox["w"])
            h = float(bbox["h"])
    else:
        x, y, w, h = [float(v) for v in bbox]
    if max(abs(x), abs(y), abs(w), abs(h)) <= 1.0:
        x, y, w, h = x * 100.0, y * 100.0, w * 100.0, h * 100.0
    x = max(0.0, min(100.0, x))
    y = max(0.0, min(100.0, y))
    w = max(1.0, min(100.0 - x, w))
    h = max(1.0, min(100.0 - y, h))
    return x, y, w, h


def compute_bbox_zoom(bbox, disp_w, disp_h, offset_x, offset_y, shell_w, shell_h, pad=0.06, max_scale=2.2, requested_scale=None):
    """Compute exact GSAP (scale, x, y) with transformOrigin='0px 0px' to focus & center bbox without clipping text."""
    bx, by, bw, bh = parse_bbox(bbox)
    cx = (bx + bw / 2.0) / 100.0 * disp_w
    cy = (by + bh / 2.0) / 100.0 * disp_h
    px_w = max(1.0, bw / 100.0 * disp_w)
    px_h = max(1.0, bh / 100.0 * disp_h)

    fit_sx = (shell_w * (1.0 - 2.0 * pad)) / px_w
    fit_sy = (shell_h * (1.0 - 2.0 * pad)) / px_h
    fit_s = min(fit_sx, fit_sy)

    if requested_scale is not None:
        s = min(float(requested_scale), fit_s, float(max_scale))
    else:
        s = min(fit_s, float(max_scale))
    s = max(1.0, round(s, 3))

    # Center bbox midpoint into slide midpoint
    tx = (shell_w / 2.0) - offset_x - s * cx
    ty = (shell_h / 2.0) - offset_y - s * cy

    # Clamp edges so scaled image fills slide without empty margin
    scaled_w = disp_w * s
    scaled_h = disp_h * s
    if scaled_w >= shell_w:
        tx_min = shell_w - offset_x - scaled_w
        tx_max = -offset_x
        tx = max(tx_min, min(tx_max, tx))
    else:
        tx = (shell_w - scaled_w) / 2.0 - offset_x

    if scaled_h >= shell_h:
        ty_min = shell_h - offset_y - scaled_h
        ty_max = -offset_y
        ty = max(ty_min, min(ty_max, ty))
    else:
        ty = (shell_h - scaled_h) / 2.0 - offset_y

    return round(s, 3), round(tx, 1), round(ty, 1)


def probe_audio_dur(path):
    return round(
        float(
            subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                text=True,
            ).strip()
        ),
        3,
    )


def fetch_available_voices():
    try:
        with urllib.request.urlopen(f"{API_BASE}/api/v1/tts/voices", timeout=15) as r:
            data = json.loads(r.read().decode("utf-8"))
        avail = {v["voice_id"] for v in data.get("voices", [])}
        pool = [v for v in NATURAL_VOICE_POOL if v in avail]
        return pool or list(avail)
    except Exception:
        return list(NATURAL_VOICE_POOL)


def apply_emphasis(text):
    """Append a period after every word for dramatic word-by-word TTS emphasis (ideal for 3-7 word twists)."""
    words = [w.strip(".,!?;:") for w in text.strip().split() if w.strip(".,!?;:")]
    return ". ".join(words) + "." if words else text


def synthesize_tts(text, voice_id, speed, out_wav):
    payload = json.dumps({"text": text, "voice_id": voice_id, "speed": speed}).encode("utf-8")
    req = urllib.request.Request(
        f"{API_BASE}/api/v1/tts/synthesize",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        res = json.loads(resp.read().decode("utf-8"))
    src_wav = res.get("storage_dir")
    if not src_wav and res.get("file_path"):
        src_wav = os.path.join("/Users/tranhung/programing/mmo/social_media_poster", res["file_path"])
    shutil.copy2(src_wav, out_wav)
    return round(float(res["duration_sec"]), 3)


def avatar_html(rel_src=None, show_plus=False, size=50):
    inner = f'<img src="{rel_src}" alt="" />' if rel_src else SVG_DEFAULT_AVATAR
    plus = '<span class="plus-badge">+</span>' if show_plus else ""
    return f'<div class="av-wrap" style="width:{size}px;height:{size}px;"><div class="av-circle">{inner}</div>{plus}</div>'


def action_bar_html(stats):
    likes = stats.get("likes", "")
    replies = stats.get("replies", "")
    reposts = stats.get("reposts", "")
    shares = stats.get("shares", "")

    def item(svg, val):
        v = f"<span>{val}</span>" if val else ""
        return f'<span class="act">{svg}{v}</span>'

    return (
        '<div class="act-bar" data-layout-ignore="true">'
        + item(SVG_HEART, likes)
        + item(SVG_COMMENT, replies)
        + item(SVG_REPOST, reposts)
        + item(SVG_SHARE, shares)
        + f'<span class="act">{SVG_BOOKMARK}</span>'
        + "</div>"
    )


def author_liked_html(author_av_rel):
    if not author_av_rel:
        return ""
    return f'<span class="liked-by-author"><span class="lba-heart">♥</span><img class="lba-av" src="{author_av_rel}" alt="" /></span>'


def copy_or_crop_media(src_path, dst_path, crop=None):
    if crop:
        w, h, x, y = crop
        subprocess.run(
            ["ffmpeg", "-y", "-i", src_path, "-vf", f"crop={w}:{h}:{x}:{y}", dst_path],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        shutil.copy2(src_path, dst_path)


def resolve_project_dir(raw_proj_dir, root_dir=PROJECTS_ROOT):
    """Ensure every generated project lives under threads/<index>-<slug> where index = existing count + 1."""
    os.makedirs(root_dir, exist_ok=True)
    base = os.path.basename(raw_proj_dir.rstrip("/\\"))
    if re.match(r"^\d+-", base):
        return os.path.join(root_dir, base)
    existing = [
        d for d in os.listdir(root_dir)
        if not d.startswith(".") and os.path.isdir(os.path.join(root_dir, d))
    ]
    next_idx = len(existing) + 1
    while os.path.exists(os.path.join(root_dir, f"{next_idx}-{base}")):
        next_idx += 1
    return os.path.join(root_dir, f"{next_idx}-{base}")


def build_episode(cfg_path):
    with open(cfg_path, encoding="utf-8") as f:
        cfg = json.load(f)

    proj_dir = resolve_project_dir(cfg["project_dir"])
    cfg["project_dir"] = proj_dir
    title = cfg.get("title", proj_dir)
    channel_tag = cfg.get("channel_tag", "@threads.story.vn")
    default_speed = float(cfg.get("tts_speed", 1.15))

    # 1. Init HyperFrames project
    if os.path.exists(proj_dir):
        shutil.rmtree(proj_dir)
    subprocess.run(
        ["node", CLI_SCRIPT, "--cli-version", CLI_VERSION, "init", proj_dir, "--skip-skills", "--skill=hyperframes"],
        check=True,
    )

    # Persist episode.json inside the project directory
    with open(os.path.join(proj_dir, "episode.json"), "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)

    # Clean up loose duplicate in root if user passed a root file
    abs_cfg = os.path.abspath(cfg_path)
    target_cfg = os.path.abspath(os.path.join(proj_dir, "episode.json"))
    if abs_cfg != target_cfg and os.path.exists(abs_cfg):
        try:
            os.remove(abs_cfg)
        except OSError:
            pass

    assets_dir = os.path.join(proj_dir, "assets")
    comp_dir = os.path.join(proj_dir, "compositions")
    for sub in ["vo", "avatars", "media", "meme-video", "meme-sfx", "bg-music", "bg-video"]:
        os.makedirs(os.path.join(assets_dir, sub), exist_ok=True)
    os.makedirs(comp_dir, exist_ok=True)

    if os.path.exists("THREADS_VIDEO_RULES.md"):
        shutil.copy2("THREADS_VIDEO_RULES.md", os.path.join(proj_dir, "THREADS_VIDEO_RULES.md"))

    # 2. Prepare looped background video & BGM
    bg_src = cfg["bg_video"]
    _, _, bg_dur = probe_video_info(bg_src)
    loops = max(1, int(600 // max(bg_dur, 1.0)))
    bg_rel = "assets/bg-video/bg_loop.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-stream_loop", str(loops), "-i", bg_src, "-c", "copy", "-an", os.path.join(proj_dir, bg_rel)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    bgm_src = cfg["bgm"]
    bgm_rel = f"assets/bg-music/{os.path.basename(bgm_src)}"
    shutil.copy2(bgm_src, os.path.join(proj_dir, bgm_rel))
    bgm_vol = float(cfg.get("bgm_volume", 0.15))

    # 3. Copy avatars
    avatar_rels = {}
    for handle, src in cfg.get("avatars", {}).items():
        if src and os.path.exists(src):
            ext = os.path.splitext(src)[1] or ".jpg"
            rel = f"assets/avatars/{handle}{ext}"
            shutil.copy2(src, os.path.join(proj_dir, rel))
            avatar_rels[handle] = rel
    author_handle = cfg.get("author_handle", "")
    author_av_rel = avatar_rels.get(author_handle)

    # 4. Deterministic random voice casting (Rule 2.1: 1 speaker = 1 fixed voice across entire video)
    voice_pool = fetch_available_voices()
    rng = random.Random(cfg.get("voice_seed", 42))
    rng.shuffle(voice_pool)
    voice_cast = dict(cfg.get("voice_cast", {}))

    def get_voice(speaker, override=None):
        if override:
            return override
        if speaker not in voice_cast:
            used = set(voice_cast.values())
            avail = [v for v in voice_pool if v not in used] or voice_pool
            voice_cast[speaker] = avail[0]
        return voice_cast[speaker]

    # Helpers to copy SFX & meme videos on demand
    copied_sfx = {}
    copied_memes = {}

    def ensure_sfx(src):
        if src not in copied_sfx:
            rel = f"assets/meme-sfx/{os.path.basename(src)}"
            shutil.copy2(src, os.path.join(proj_dir, rel))
            copied_sfx[src] = (rel, probe_audio_dur(src))
        return copied_sfx[src]

    IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
    MAX_MEME_W = int(1080 * 0.90)  # 972px (max 90% screen width)
    MAX_MEME_H = int(1920 * 0.65)  # 1248px (max 65% screen height)

    def ensure_meme(src):
        if src not in copied_memes:
            rel = f"assets/meme-video/{os.path.basename(src)}"
            shutil.copy2(src, os.path.join(proj_dir, rel))
            ext = os.path.splitext(src)[1].lower()
            if ext in IMAGE_EXTS:
                w, h = probe_image_size(src)
                copied_memes[src] = (rel, w, h, 2.4, True)
            else:
                w, h, dur = probe_video_info(src)
                copied_memes[src] = (rel, w, h, dur, False)
        return copied_memes[src]

    # Global timeline tracks
    t = 0.0
    scenes_meta = []
    vos_meta = []
    sfxs_meta = []
    memes_meta = []
    vo_counter = 0
    sfx_counter = 0
    meme_counter = 0
    media_counter = 0
    snapshot_hints = []

    def next_vo(speaker, spoken_text, start_t, voice_override=None, emphasize=False):
        nonlocal vo_counter
        vo_counter += 1
        cid = f"vo_{vo_counter:03d}"
        vid = get_voice(speaker, voice_override)
        # Rule 6.1 enforcement: Only use 1 of 2 (comedic voice OR staccato emphasis)
        if voice_override and emphasize:
            print(f"  [Rule 6.1 Guard] '{spoken_text[:30]}...' has both voice_override and emphasize. Disabling emphasize to keep speech natural.")
            emphasize = False
        tts_text = apply_emphasis(spoken_text) if emphasize else spoken_text
        out_wav = os.path.join(assets_dir, "vo", f"{cid}.wav")
        dur = synthesize_tts(tts_text, vid, default_speed, out_wav)
        vos_meta.append((cid, f"assets/vo/{cid}.wav", round(start_t, 3), dur))
        print(f"  VO {cid} [{speaker} -> {vid}]: {dur:.3f}s | {tts_text[:48]}")
        return round(start_t + dur, 3), dur

    def add_sfx_item(src, start_t, vol=0.78, max_dur=None):
        nonlocal sfx_counter
        sfx_counter += 1
        rel, dur = ensure_sfx(src)
        d_use = round(min(dur, max_dur) if max_dur else dur, 3)
        sfxs_meta.append((f"sfx_{sfx_counter:03d}", rel, round(start_t, 3), d_use, vol))
        return round(start_t + d_use, 3)

    def add_meme_item(mcfg, anchor_t, during_vo=False, card_bottom_y=980):
        nonlocal meme_counter
        meme_counter += 1
        rel, nw, nh, ndur, is_image = ensure_meme(mcfg["src"])
        start_t = round(anchor_t + float(mcfg.get("offset", 0.0)), 3)
        dur = round(float(mcfg.get("duration", min(ndur, 2.4))), 3)

        # Max allowed box: never exceed 90% screen width (972px) and 65% screen height (1248px).
        # During VO playback, meme MUST NOT overlap the Threads card -> constrain to space below card.
        avail_below_h = max(200, 1730 - (int(card_bottom_y) + 24))
        cap_w = MAX_MEME_W
        cap_h = min(MAX_MEME_H, avail_below_h) if during_vo else MAX_MEME_H

        if "width" in mcfg and "height" in mcfg:
            w, h = int(mcfg["width"]), int(mcfg["height"])
        elif "height" in mcfg:
            h = int(mcfg["height"])
            w = int(round(h * nw / nh))
        elif "width" in mcfg:
            w = int(mcfg["width"])
            h = int(round(w * nh / nw))
        else:
            # Auto-size large & punchy within allowed bounds (preserving aspect ratio)
            scale_k = min(cap_w / nw, cap_h / nh)
            if not during_vo:
                # Cap square/vertical slightly for clean breathing room if needed, still up to 90%W x 65%H
                scale_k = min(scale_k, (MAX_MEME_W * 0.96) / nw if nw >= nh else (MAX_MEME_H * 0.92) / nh)
            w = int(round(nw * scale_k))
            h = int(round(nh * scale_k))

        # Hard clamp to 90% width x 65% height (and below-card height when during_vo)
        if w > cap_w or h > cap_h:
            clamp_k = min(cap_w / max(w, 1), cap_h / max(h, 1))
            w = int(round(w * clamp_k))
            h = int(round(h * clamp_k))

        left = (1080 - w) // 2

        if during_vo:
            # Strict no-overlap rule during VO
            place = "below"
            z_idx = 20
            min_top = int(card_bottom_y) + 24
            if "top" in mcfg:
                top = max(min_top, min(1730 - h, int(mcfg["top"])))
            else:
                top = min_top + max(0, (1730 - min_top - h) // 2)
        else:
            # No VO playing: free to overlay/center and scale large up to 90%W x 65%H
            place = mcfg.get("placement", "overlay")
            z_idx = 30 if place in ("overlay", "center", "above") else 20
            if "top" in mcfg:
                top = max(120, min(1740 - h, int(mcfg["top"])))
            elif place in ("overlay", "center"):
                top = max(180, (1920 - h) // 2 - 20)
            elif place == "above":
                top = 120
            else:
                top = min(1730 - h, max(int(card_bottom_y) + 20, 980))

        has_audio = False if is_image else bool(mcfg.get("has_audio", False))
        meme_vol = float(mcfg.get("volume", 1.45))
        caption = mcfg.get("caption", "")
        memes_meta.append((f"meme_{meme_counter:03d}", rel, start_t, dur, left, top, w, h, z_idx, has_audio, meme_vol, caption, is_image))
        if mcfg.get("sfx"):
            add_sfx_item(mcfg["sfx"], start_t, vol=float(mcfg.get("sfx_volume", 0.90)), max_dur=mcfg.get("sfx_max_dur"))
        return round(start_t + dur, 3)

    def stage_media(src_path, crop=None):
        nonlocal media_counter
        media_counter += 1
        ext = os.path.splitext(src_path)[1] or ".jpg"
        rel = f"assets/media/m_{media_counter:03d}{ext}"
        copy_or_crop_media(src_path, os.path.join(proj_dir, rel), crop=crop)
        return rel

    def prepare_media_specs(media_list, avail_w, explicit_box=None):
        """Stage media files, probe native dimensions, and compute auto-width shell with max 9:16 height."""
        if not media_list:
            return None
        staged = []
        for m in media_list:
            rel = stage_media(m["src"], crop=m.get("crop"))
            iw, ih = probe_image_size(os.path.join(proj_dir, rel))
            staged.append((m, rel, iw, ih))

        if explicit_box and explicit_box != "auto":
            shell_w, shell_h = int(explicit_box[0]), int(explicit_box[1])
            max_h_9_16 = int(round(shell_w * 16.0 / 9.0))
            shell_h = min(shell_h, max_h_9_16)
        else:
            shell_w = int(avail_w)
            max_h_9_16 = int(round(shell_w * 16.0 / 9.0))
            nat_heights = [int(round(shell_w * ih / max(iw, 1))) for _, _, iw, ih in staged]
            shell_h = min(max(nat_heights), max_h_9_16)

        slides = []
        for m, rel, iw, ih in staged:
            fit_k = min(shell_w / max(iw, 1), shell_h / max(ih, 1))
            disp_w = int(round(iw * fit_k))
            disp_h = int(round(ih * fit_k))
            off_x = (shell_w - disp_w) // 2
            off_y = (shell_h - disp_h) // 2
            slides.append({
                "cfg": m,
                "rel": rel,
                "iw": iw,
                "ih": ih,
                "disp_w": disp_w,
                "disp_h": disp_h,
                "off_x": off_x,
                "off_y": off_y,
            })
        return {"shell_w": shell_w, "shell_h": shell_h, "slides": slides}

    # 5. Build each scene
    for idx, sc in enumerate(cfg["scenes"]):
        sid = sc.get("id", f"scene-{idx+1}")
        stype = sc["type"]  # "post" | "comment" | "thread"
        s_start = t
        cur = s_start
        max_end = s_start

        if sc.get("entry_sfx"):
            add_sfx_item(sc["entry_sfx"], s_start + 0.04, vol=float(sc.get("entry_sfx_volume", 0.65)), max_dur=0.8)

        cur = round(s_start + 0.20, 3)

        # Pre-stage media & compute exact Threads card height / bottom Y before scheduling memes
        post_spec = comment_spec = parent_spec = child_spec = None
        if stype == "post":
            post_spec = prepare_media_specs(sc["post"].get("media", []), avail_w=812, explicit_box=sc.get("media_box"))
            text_lines = max(1, (len(" ".join(s["display"] for s in sc["post"].get("segments", []))) // 36) + 1)
            est_card_h = 180 + text_lines * 42 + (post_spec["shell_h"] + 16 if post_spec else 0)
        elif stype == "comment":
            comment_spec = prepare_media_specs(sc["comment"].get("media", []), avail_w=742, explicit_box=sc.get("media_box"))
            text_lines = max(1, (len(" ".join(s["display"] for s in sc["comment"].get("segments", []))) // 32) + 1)
            est_card_h = 165 + text_lines * 40 + (comment_spec["shell_h"] + 16 if comment_spec else 0)
        elif stype == "thread":
            parent_spec = prepare_media_specs(sc["parent"].get("media", []), avail_w=748, explicit_box=sc.get("parent_media_box"))
            child_spec = prepare_media_specs(sc["child"].get("media", []), avail_w=704, explicit_box=sc.get("child_media_box"))
            p_lines = max(1, (len(" ".join(s["display"] for s in sc["parent"].get("segments", []))) // 34) + 1)
            c_lines = max(1, (len(" ".join(s["display"] for s in sc["child"].get("segments", []))) // 32) + 1)
            est_card_h = (
                260
                + (p_lines + c_lines) * 38
                + (parent_spec["shell_h"] + 16 if parent_spec else 0)
                + (child_spec["shell_h"] + 16 if child_spec else 0)
            )
        else:
            raise ValueError(f"Unsupported scene type: {stype}")

        if "top" in sc:
            card_top = int(sc["top"])
        elif est_card_h >= 820:
            card_top = max(130, (1920 - est_card_h) // 2 - 90)
        else:
            card_top = max(210, (1920 - 520 - est_card_h) // 2)
        card_bottom_y = min(1680, card_top + est_card_h)
        stage_style = f' style="top:{card_top}px;bottom:auto;justify-content:flex-start;padding-bottom:0;"'

        def schedule_post_vo_fx(item, vo_start, vo_end, default_pause):
            nonlocal cur, max_end
            next_cur = round(vo_end + float(item.get("pause_after", default_pause)), 3)
            for m in item.get("memes", []):
                has_audio = bool(m.get("has_audio", False))
                has_sfx = bool(m.get("sfx"))
                after_vo = bool(m.get("after_vo", has_audio or has_sfx))
                anchor = vo_end if after_vo else vo_start
                during_vo = not after_vo
                m_end = add_meme_item(m, anchor, during_vo=during_vo, card_bottom_y=card_bottom_y)
                max_end = max(max_end, m_end)
                if after_vo or has_audio:
                    next_cur = max(next_cur, round(m_end + 0.08, 3))
            for sx in item.get("sfx", []):
                after_vo = bool(sx.get("after_vo", False))
                anchor = vo_end if after_vo else vo_start
                sx_start = round(anchor + float(sx.get("offset", 0.0)), 3)
                sx_end = add_sfx_item(sx["src"], sx_start, vol=float(sx.get("volume", 0.78)), max_dur=sx.get("max_dur"))
                max_end = max(max_end, sx_end)
                if after_vo and sx.get("wait", True):
                    next_cur = max(next_cur, round(sx_end + 0.06, 3))
            cur = next_cur
            max_end = max(max_end, cur)

        # Helper to schedule text segments for a node (post / parent comment / child reply)
        def schedule_segments(node, prefix):
            nonlocal cur, max_end
            segs = node.get("segments", [])
            seg_html_parts = []
            seg_tweens = []
            for j, seg in enumerate(segs):
                seg_id = f"{prefix}-seg-{j}"
                seg_html_parts.append(f'<span id="{seg_id}" class="seg">{seg["display"]}</span>')
                local_st = round(cur - s_start, 3)
                seg_tweens.append(
                    f'    tl.fromTo("#{seg_id}", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.16, ease: "power2.out" }}, {local_st});'
                )
                end_t, _ = next_vo(
                    seg.get("speaker", node["handle"]),
                    seg["spoken"],
                    cur,
                    voice_override=seg.get("voice_override"),
                    emphasize=bool(seg.get("emphasize", False)),
                )
                schedule_post_vo_fx(seg, cur, end_t, 0.08)
            return "<br/>".join(seg_html_parts) if node.get("line_breaks") else " ".join(seg_html_parts), seg_tweens

        # Helper to build embedded media (single image OR multi-slide carousel) using pre-staged spec
        def schedule_media(media_spec, prefix, centered=True):
            nonlocal cur, max_end
            if not media_spec or not media_spec["slides"]:
                return "", [], []

            shell_w = media_spec["shell_w"]
            shell_h = media_spec["shell_h"]
            slides = media_spec["slides"]
            is_carousel = len(slides) > 1
            slides_html = []
            css_rules = []
            js_init = []
            js_tweens = []

            for mi, sl in enumerate(slides):
                m = sl["cfg"]
                img_rel = sl["rel"]
                disp_w, disp_h = sl["disp_w"], sl["disp_h"]
                off_x, off_y = sl["off_x"], sl["off_y"]
                img_id = f"{prefix}-img-{mi}"
                mode = m.get("mode", "full_image")  # "full_image" | "chat_reveal"
                pill = f'<span class="slide-pill">{mi+1}/{len(slides)}</span>' if is_carousel else ""

                # Determine whether this slide uses bbox-based zoom (exact math with transformOrigin="0px 0px")
                has_bbox_zoom = bool(m.get("bbox")) or (isinstance(m.get("zoom"), dict) and bool(m["zoom"].get("bbox")))
                if mode == "chat_reveal":
                    for blk in m.get("blocks", []):
                        if blk.get("bbox") or (isinstance(blk.get("zoom"), dict) and blk["zoom"].get("bbox")):
                            has_bbox_zoom = True
                            break

                if has_bbox_zoom:
                    init_origin = "0px 0px"
                else:
                    init_origin = m.get("zoom_origin", "50% 80%" if mode == "chat_reveal" else "50% 50%")

                if mode == "chat_reveal":
                    css_rules.append(f"#{img_id} {{ clip-path: inset(0% 0% 100% 0%); }}")
                    js_init.append(
                        f'    tl.set("#{img_id}", {{ clipPath: "inset(0% 0% 100% 0%)", scale: 1, x: 0, y: 0, transformOrigin: "{init_origin}" }}, 0);'
                    )
                else:
                    js_init.append(
                        f'    tl.set("#{img_id}", {{ scale: 1, x: 0, y: 0, transformOrigin: "{init_origin}" }}, 0);'
                    )

                slide_bg = m.get("backdrop", "#1c1c20")
                slides_html.append(
                    f'<div class="carousel-slide" style="width:{shell_w}px;height:{shell_h}px;background:{slide_bg};">{pill}'
                    f'<img id="{img_id}" src="{img_rel}" style="left:{off_x}px;top:{off_y}px;width:{disp_w}px;height:{disp_h}px;" alt="" /></div>'
                )

                # Swipe from previous slide
                if mi > 0:
                    swipe_local = round(cur - s_start, 3)
                    add_sfx_item(m.get("swipe_sfx", "assets/meme-sfx/sfx_whoosh_01.mp3"), cur, vol=0.55, max_dur=0.65)
                    prev_x = -(mi - 1) * shell_w
                    next_x = -mi * shell_w
                    js_tweens.append(
                        f'    tl.fromTo("#{prefix}-track", {{ x: {prev_x} }}, {{ x: {next_x}, duration: 0.42, ease: "power3.inOut", immediateRender: false }}, {swipe_local});'
                    )
                    cur = round(cur + 0.44, 3)

                cur_s, cur_tx, cur_ty = 1.0, 0.0, 0.0

                def apply_zoom_tween(z_cfg, bbox_direct, at_local, snap_t):
                    nonlocal cur_s, cur_tx, cur_ty
                    if z_cfg == "reset" or (isinstance(z_cfg, dict) and z_cfg.get("reset")):
                        dur_z = float(z_cfg.get("duration", 0.35)) if isinstance(z_cfg, dict) else 0.35
                        js_tweens.append(
                            f'    tl.fromTo("#{img_id}", {{ scale: {cur_s}, x: {cur_tx}, y: {cur_ty} }}, {{ scale: 1, x: 0, y: 0, duration: {dur_z}, ease: "power3.out", immediateRender: false }}, {at_local});'
                        )
                        cur_s, cur_tx, cur_ty = 1.0, 0.0, 0.0
                        return

                    bbox = bbox_direct or (z_cfg.get("bbox") if isinstance(z_cfg, dict) else None)
                    dur_z = float(z_cfg.get("duration", 0.38)) if isinstance(z_cfg, dict) else 0.38
                    if bbox is not None:
                        pad = float(z_cfg.get("pad", 0.06)) if isinstance(z_cfg, dict) else 0.06
                        max_s = float(z_cfg.get("max_scale", 2.2)) if isinstance(z_cfg, dict) else 2.2
                        req_s = z_cfg.get("scale") if isinstance(z_cfg, dict) else None
                        new_s, new_tx, new_ty = compute_bbox_zoom(
                            bbox, disp_w, disp_h, off_x, off_y, shell_w, shell_h,
                            pad=pad, max_scale=max_s, requested_scale=req_s,
                        )
                        js_tweens.append(
                            f'    tl.fromTo("#{img_id}", {{ scale: {cur_s}, x: {cur_tx}, y: {cur_ty} }}, {{ scale: {new_s}, x: {new_tx}, y: {new_ty}, duration: {dur_z}, ease: "power3.out", immediateRender: false }}, {at_local});'
                        )
                        cur_s, cur_tx, cur_ty = new_s, new_tx, new_ty
                        snapshot_hints.append(round(snap_t, 2))
                    elif isinstance(z_cfg, dict) and "scale" in z_cfg:
                        new_s = float(z_cfg["scale"])
                        js_tweens.append(
                            f'    tl.fromTo("#{img_id}", {{ scale: {cur_s} }}, {{ scale: {new_s}, duration: {dur_z}, ease: "power3.out", immediateRender: false }}, {at_local});'
                        )
                        cur_s = new_s
                        snapshot_hints.append(round(snap_t, 2))

                if mode == "full_image":
                    hold = float(m.get("hold_sec", 1.5))
                    if m.get("zoom") or m.get("bbox"):
                        z = m.get("zoom") if isinstance(m.get("zoom"), dict) else {}
                        z_t = round(cur + float(z.get("delay", 0.35)), 3)
                        z_local = round(z_t - s_start, 3)
                        apply_zoom_tween(m.get("zoom"), m.get("bbox"), z_local, z_t + 0.5)
                    for mm in m.get("memes", []):
                        max_end = max(max_end, add_meme_item(mm, cur, during_vo=False, card_bottom_y=card_bottom_y))
                    for sx in m.get("sfx", []):
                        add_sfx_item(sx["src"], cur + float(sx.get("offset", 0)), vol=float(sx.get("volume", 0.65)))
                    cur = round(cur + hold, 3)
                    max_end = max(max_end, cur)

                elif mode == "chat_reveal":
                    prev_clip = 100.0
                    for bi, blk in enumerate(m.get("blocks", [])):
                        blk_local = round(cur - s_start, 3)
                        target_clip = float(blk["bottom_clip_pct"])
                        if blk.get("zoom") or blk.get("bbox"):
                            z_local = round(max(0.0, blk_local - 0.08), 3)
                            apply_zoom_tween(blk.get("zoom"), blk.get("bbox"), z_local, cur + 0.6)
                        js_tweens.append(
                            f'    tl.fromTo("#{img_id}", {{ clipPath: "inset(0% 0% {prev_clip}% 0%)" }}, {{ clipPath: "inset(0% 0% {target_clip}% 0%)", duration: 0.24, ease: "power2.out", immediateRender: false }}, {blk_local});'
                        )
                        prev_clip = target_clip
                        end_t, _ = next_vo(
                            blk["speaker"],
                            blk["spoken"],
                            cur,
                            voice_override=blk.get("voice_override"),
                            emphasize=bool(blk.get("emphasize", False)),
                        )
                        schedule_post_vo_fx(blk, cur, end_t, 0.16)

            if is_carousel:
                js_init.append(f'    tl.set("#{prefix}-track", {{ x: 0 }}, 0);')

            margin_css = "14px auto 0 auto" if centered else "12px 0 0 0"
            bg_col = slides[0]["cfg"].get("backdrop", "#1c1c20")
            total_w = shell_w * len(slides)
            html_out = (
                f'<div class="carousel-shell" style="margin:{margin_css};width:{shell_w}px;height:{shell_h}px;background:{bg_col};" data-layout-allow-overflow="true">'
                f'<div id="{prefix}-track" class="carousel-track" style="width:{total_w}px;height:{shell_h}px;">'
                + "".join(slides_html)
                + "</div></div>"
            )
            return html_out, css_rules, js_init + js_tweens

        extra_css = """
    .carousel-shell {
      position: relative; border-radius: 16px; overflow: hidden; border: 1px solid #2f2f32;
    }
    .carousel-track { display: flex; }
    .carousel-slide { position: relative; flex-shrink: 0; overflow: hidden; }
    .carousel-slide img { position: absolute; object-fit: contain; display: block; }
    .slide-pill {
      position: absolute; top: 12px; right: 12px;
      background: rgba(0, 0, 0, 0.72); color: #fff;
      font-size: 18px; font-weight: 600; padding: 4px 12px; border-radius: 999px; z-index: 5;
    }
"""

        if stype == "post":
            node = sc["post"]
            seg_html, seg_js = schedule_segments(node, f"{sid}-p")
            med_html, med_css, med_js = schedule_media(post_spec, f"{sid}-pm", centered=True)
            extra_css += "\n    " + "\n    ".join(med_css)
            av_rel = avatar_rels.get(node["handle"])
            body_html = f"""    <div class="stage"{stage_style}>
      <div id="{sid}-card" class="t-card">
        <div class="t-row">
          <div class="t-main-head">
            <div class="t-user-left">
              {avatar_html(av_rel, show_plus=True, size=50)}
              <div class="t-meta"><span class="t-handle">{node["handle"]}</span></div>
            </div>
            <div class="t-right-meta">{SVG_DOTS}</div>
          </div>
          <div class="t-body">{seg_html}</div>
          {med_html}
          {action_bar_html(node.get("stats", {}))}
        </div>
      </div>
    </div>"""
            all_js = [
                f'    tl.fromTo("#{sid}-card", {{ opacity: 0, y: 20, scale: 0.98 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.22, ease: "power3.out" }}, 0.02);'
            ] + seg_js + med_js

        elif stype == "comment":
            node = sc["comment"]
            seg_html, seg_js = schedule_segments(node, f"{sid}-c")
            med_html, med_css, med_js = schedule_media(comment_spec, f"{sid}-cm", centered=False)
            extra_css += "\n    " + "\n    ".join(med_css)
            is_author = bool(node.get("is_author", False))
            pill = '<span class="t-author-pill">Author</span>' if is_author else ""
            liked = author_liked_html(author_av_rel) if node.get("author_liked") else ""
            av_rel = avatar_rels.get(node["handle"])
            body_html = f"""    <div class="stage"{stage_style}>
      <div id="{sid}-card" class="t-card">
        <div class="t-row">
          <div class="t-cmt-grid">
            <div class="t-col-left">{avatar_html(av_rel, show_plus=not is_author, size=52)}</div>
            <div class="t-col-right">
              <div class="t-cmt-head">
                <div class="t-meta"><span class="t-handle">{node["handle"]}</span>{pill}</div>
                <div class="t-right-meta">{liked}{SVG_DOTS}</div>
              </div>
              <div class="t-body">{seg_html}</div>
              {med_html}
              {action_bar_html(node.get("stats", {}))}
            </div>
          </div>
        </div>
      </div>
    </div>"""
            all_js = [
                f'    tl.fromTo("#{sid}-card", {{ opacity: 0, y: 20, scale: 0.97 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.22, ease: "power3.out" }}, 0.02);'
            ] + seg_js + med_js

        elif stype == "thread":
            parent = sc["parent"]
            child = sc["child"]
            p_local = round(cur - s_start, 3)
            p_seg_html, p_seg_js = schedule_segments(parent, f"{sid}-p")
            p_med_html, p_med_css, p_med_js = schedule_media(parent_spec, f"{sid}-pm", centered=False)
            cur = round(cur + float(sc.get("reply_gap", 0.25)), 3)
            c_local = round(cur - s_start, 3)
            c_seg_html, c_seg_js = schedule_segments(child, f"{sid}-c")
            c_med_html, c_med_css, c_med_js = schedule_media(child_spec, f"{sid}-cm", centered=False)
            extra_css += "\n    " + "\n    ".join(p_med_css + c_med_css)

            p_av = avatar_rels.get(parent["handle"])
            c_av = avatar_rels.get(child["handle"])
            p_liked = author_liked_html(author_av_rel) if parent.get("author_liked") else ""
            c_author = bool(child.get("is_author", False))
            c_pill = '<span class="t-author-pill">Author</span>' if c_author else ""
            body_html = f"""    <div class="stage"{stage_style}>
      <div id="{sid}-card" class="t-card">
        <div class="t-thread-wrap">
          <div id="{sid}-parent" class="t-parent-row">
            <div class="t-col-left">{avatar_html(p_av, show_plus=True, size=48)}</div>
            <div id="{sid}-line" class="t-curve-line"></div>
            <div class="t-col-right">
              <div class="t-cmt-head">
                <div class="t-meta"><span class="t-handle">{parent["handle"]}</span></div>
                <div class="t-right-meta">{p_liked}{SVG_DOTS}</div>
              </div>
              <div class="t-body" style="font-size:26px;">{p_seg_html}</div>
              {p_med_html}
              {action_bar_html(parent.get("stats", {}))}
            </div>
          </div>

          <div id="{sid}-child" class="t-child-row">
            <div class="t-col-left">{avatar_html(c_av, show_plus=not c_author, size=44)}</div>
            <div class="t-col-right">
              <div class="t-cmt-head">
                <div class="t-meta"><span class="t-handle">{child["handle"]}</span>{c_pill}</div>
                <div class="t-right-meta">{SVG_DOTS}</div>
              </div>
              <div class="t-body" style="font-size:26px;">{c_seg_html}</div>
              {c_med_html}
              {action_bar_html(child.get("stats", {}))}
            </div>
          </div>
        </div>
      </div>
    </div>"""
            all_js = (
                [
                    f'    tl.fromTo("#{sid}-card", {{ opacity: 0, y: 20, scale: 0.97 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.22, ease: "power3.out" }}, 0.02);',
                    f'    tl.fromTo("#{sid}-parent", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.18 }}, {p_local});',
                    f'    tl.fromTo("#{sid}-line", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.18 }}, {round(max(0.0, c_local - 0.08), 3)});',
                    f'    tl.fromTo("#{sid}-child", {{ opacity: 0, y: 14 }}, {{ opacity: 1, y: 0, duration: 0.22, ease: "power3.out" }}, {c_local});',
                ]
                + p_seg_js + p_med_js + c_seg_js + c_med_js
            )
        else:
            raise ValueError(f"Unsupported scene type: {stype}")

        # Scene-level memes after reading (no VO playing -> free to overlay & scale large)
        for mm in sc.get("memes", []):
            max_end = max(max_end, add_meme_item(mm, cur, during_vo=False, card_bottom_y=card_bottom_y))

        tail_pad = float(sc.get("tail_pad", 0.55))
        s_end = round(max(cur + tail_pad, max_end + 0.15), 3)
        s_dur = round(s_end - s_start, 3)
        scenes_meta.append((sid, s_start, s_dur))
        t = s_end

        scene_tpl = f"""<template>
  <style>{BASE_CSS}{extra_css}
  </style>
  <div id="root" data-composition-id="{sid}" data-width="1080" data-height="1920">
{body_html}
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
{chr(10).join(all_js)}
    window.__timelines["{sid}"] = tl;
  </script>
</template>
"""
        with open(os.path.join(comp_dir, f"{sid}.html"), "w", encoding="utf-8") as f:
            f.write(scene_tpl)

    total_dur = round(t, 3)

    # 6. Write root index.html
    scene_hosts_html = "\n".join(
        f'      <div id="{sid}" data-composition-id="{sid}" data-composition-src="compositions/{sid}.html" data-start="{st}" data-duration="{du}" data-track-index="1" data-track-kind="graphics" data-width="1080" data-height="1920" style="z-index: 10;"></div>'
        for sid, st, du in scenes_meta
    )
    memes_parts = []
    for mid, rel, st, du, left, top, w, h, z_idx, has_audio, meme_vol, caption, is_image in memes_meta:
        if is_image:
            memes_parts.append(
                f'      <img id="{mid}" class="clip meme-popup" src="{rel}" data-start="{st}" data-duration="{du}" data-track-index="2" style="left: {left}px; top: {top}px; width: {w}px; height: {h}px; z-index: {z_idx};" alt="" />'
            )
        else:
            audio_attr = f'data-has-audio="true" data-volume="{meme_vol}"' if has_audio else 'muted'
            memes_parts.append(
                f'      <video id="{mid}" class="clip meme-popup" src="{rel}" {audio_attr} playsinline data-start="{st}" data-duration="{du}" data-track-index="2" style="left: {left}px; top: {top}px; width: {w}px; height: {h}px; z-index: {z_idx};"></video>'
            )
        if caption:
            cap_top = top + h - (108 if len(caption) > 22 else 82)
            memes_parts.append(
                f'      <div id="{mid}-cap" class="clip meme-caption" data-start="{st}" data-duration="{du}" data-track-index="6" data-layout-allow-overlap="true" data-layout-allow-safe-zone="true" style="left: {left}px; top: {cap_top}px; width: {w}px; z-index: {z_idx + 1};">{caption}</div>'
            )
    memes_html = "\n".join(memes_parts)
    vos_html = "\n".join(
        f'      <audio id="{cid}" class="clip" src="{rel}" data-start="{st}" data-duration="{du}" data-volume="1.25" data-track-index="4"></audio>'
        for cid, rel, st, du in vos_meta
    )
    sfxs_html = "\n".join(
        f'      <audio id="{sid}" class="clip" src="{rel}" data-start="{st}" data-duration="{du}" data-volume="{vol}" data-track-index="5"></audio>'
        for sid, rel, st, du, vol in sfxs_meta
    )

    index_html = f"""<!DOCTYPE html>
<html lang="vi" data-composition-variables='[{{"id":"channelTag","type":"string","label":"Watermark kênh","default":"{channel_tag}"}}]'>
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>{title}</title>
    <style>
      * {{ box-sizing: border-box; margin: 0; padding: 0; }}
      html, body {{
        width: 1080px; height: 1920px; overflow: hidden;
        background: #0a0a0d; font-family: 'Inter', sans-serif;
      }}
      #root {{
        position: relative; width: 1080px; height: 1920px;
        overflow: hidden; background: #0a0a0d;
      }}
      #bg-video {{
        position: absolute; left: 0; top: 0; width: 1080px; height: 1920px;
        object-fit: cover; z-index: 1;
      }}
      #bg-dim {{
        position: absolute; inset: 0;
        background: linear-gradient(180deg, rgba(8,10,18,0.45) 0%, rgba(8,10,18,0.32) 50%, rgba(8,10,18,0.6) 100%);
        z-index: 2; pointer-events: none;
      }}
      .meme-popup {{
        position: absolute; object-fit: cover; border-radius: 28px;
        border: none; box-shadow: 0 26px 70px rgba(0, 0, 0, 0.82);
      }}
      .meme-caption {{
        position: absolute; text-align: center;
        font-size: 38px; font-weight: 900; color: #ffffff;
        padding: 0 18px; line-height: 1.2;
        text-shadow: -2px -2px 0 #000, 2px -2px 0 #000, -2px 2px 0 #000, 2px 2px 0 #000, 0 4px 16px rgba(0,0,0,0.95);
        pointer-events: none;
      }}
      #watermark {{
        position: absolute; left: 110px; top: 1755px; width: 860px;
        text-align: center; font-size: 22px; font-weight: 700;
        color: rgba(255, 255, 255, 0.62); letter-spacing: 0.04em;
        text-shadow: 0 2px 10px rgba(0,0,0,0.8); z-index: 15; pointer-events: none;
      }}
    </style>
    <script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
  </head>
  <body>
    <div
      id="root"
      data-composition-id="main"
      data-start="0"
      data-duration="{total_dur}"
      data-width="1080"
      data-height="1920"
      data-fps="30"
    >
      <video id="bg-video" class="clip" src="{bg_rel}" muted playsinline data-start="0" data-duration="{total_dur}" data-track-index="0"></video>
      <div id="bg-dim" data-layout-ignore="true"></div>

{scene_hosts_html}

{memes_html}

      <div id="watermark" data-var-text="channelTag" data-layout-ignore="true">{channel_tag}</div>

      <audio id="bgm-main" class="clip" src="{bgm_rel}" data-start="0" data-duration="{total_dur}" data-volume="{bgm_vol}" data-fade-in="1.0" data-fade-out="2.0" data-track-index="3"></audio>

{vos_html}

{sfxs_html}
    </div>
    <script>
      window.__timelines = window.__timelines || {{}};
      window.__timelines["main"] = gsap.timeline({{ paused: true }});
    </script>
  </body>
</html>
"""
    with open(os.path.join(proj_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(index_html)

    summary = {
        "project_dir": proj_dir,
        "total_duration": total_dur,
        "voice_cast": voice_cast,
        "scenes": scenes_meta,
        "vo_count": len(vos_meta),
        "meme_count": len(memes_meta),
        "snapshot_hints": sorted(set(snapshot_hints)),
    }
    with open(os.path.join(proj_dir, "build_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)

    print(f"\nDONE! Built {proj_dir}/ ({total_dur}s, {len(scenes_meta)} scenes, {len(vos_meta)} VO clips, {len(memes_meta)} memes)")
    print("Voice cast:", json.dumps(voice_cast, ensure_ascii=False))
    print("Suggested snapshot --at:", ",".join(str(x) for x in summary["snapshot_hints"][:6]))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python3 templates/threads-video/build_episode.py <episode.json>")
        sys.exit(1)
    build_episode(sys.argv[1])
