"""Pure-Pillow (PIL) Threads post/comment card renderer with zero PyQt6/fluent_blue dependency.

Renders at 2x supersampling and downscales with Lanczos for crisp anti-aliased curves,
rounded rectangles, circular avatars, action icons, and full Vietnamese Unicode text.
"""
from __future__ import annotations

import colorsys
from functools import lru_cache
import hashlib
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from ..core.models import LayoutConfig, SegmentItem, ensure_root_first

_REGULAR_FONT_CANDIDATES = [
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]

_BOLD_FONT_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]

_ITALIC_BOLD_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Arial Bold Italic.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "C:/Windows/Fonts/segoeuiz.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf",
]


@lru_cache(maxsize=32)
def _load_font(kind: str, pixel_size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        _BOLD_FONT_CANDIDATES
        if kind == "bold"
        else _ITALIC_BOLD_CANDIDATES
        if kind == "bold_italic"
        else _REGULAR_FONT_CANDIDATES
    )
    for path in candidates:
        p = Path(path)
        if p.exists():
            try:
                index = 1 if (kind == "bold" and p.name == "HelveticaNeue.ttc") else 0
                return ImageFont.truetype(str(p), size=pixel_size, index=index)
            except Exception:
                continue
    return ImageFont.load_default()


def format_metric(n: int) -> str:
    if n >= 1_000_000:
        v = n / 1_000_000.0
        return f"{v:.1f}M".replace(".0M", "M")
    if n >= 1_000:
        v = n / 1_000.0
        return f"{v:.1f}K".replace(".0K", "K")
    return str(max(0, n))


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    cleaned = text.strip()
    if not cleaned:
        return []
    lines: list[str] = []
    for paragraph in cleaned.splitlines():
        if not paragraph.strip():
            lines.append("")
            continue
        words = paragraph.split(" ")
        current = ""
        for word in words:
            candidate = word if not current else f"{current} {word}"
            w = draw.textlength(candidate, font=font)
            if w <= max_width:
                current = candidate
            else:
                if current:
                    lines.append(current)
                # Break extra-long unbroken tokens (e.g., long URLs)
                if draw.textlength(word, font=font) > max_width:
                    chunk = ""
                    for ch in word:
                        if draw.textlength(chunk + ch, font=font) <= max_width:
                            chunk += ch
                        else:
                            if chunk:
                                lines.append(chunk)
                            chunk = ch
                    current = chunk
                else:
                    current = word
        if current:
            lines.append(current)
    return lines


def _hsv_rgb(h_deg: int, s_255: int, v_255: int) -> tuple[int, int, int]:
    r, g, b = colorsys.hsv_to_rgb((h_deg % 360) / 360.0, s_255 / 255.0, v_255 / 255.0)
    return int(r * 255), int(g * 255), int(b * 255)


def _make_avatar(seg: SegmentItem, size: int) -> Image.Image:
    avatar_img: Image.Image | None = None
    if seg.avatar_local and Path(seg.avatar_local).is_file():
        try:
            with Image.open(seg.avatar_local) as src:
                avatar_img = ImageOps.fit(src.convert("RGBA"), (size, size), method=Image.Resampling.LANCZOS)
        except Exception:
            avatar_img = None

    if avatar_img is None:
        h_bytes = hashlib.md5(seg.username.encode("utf-8")).digest()
        c1 = _hsv_rgb(h_bytes[0] % 360, 155, 215)
        c2 = _hsv_rgb((h_bytes[0] + 48) % 360, 175, 165)
        avatar_img = Image.new("RGBA", (size, size))
        px = avatar_img.load()
        for y in range(size):
            for x in range(size):
                t = (x + y) / max(1.0, 2.0 * (size - 1))
                px[x, y] = (
                    int(c1[0] * (1 - t) + c2[0] * t),
                    int(c1[1] * (1 - t) + c2[1] * t),
                    int(c1[2] * (1 - t) + c2[2] * t),
                    255,
                )
        d = ImageDraw.Draw(avatar_img)
        font = _load_font("bold", int(size * 0.44))
        initial = (seg.username[:1] or "T").upper()
        bbox = d.textbbox((0, 0), initial, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        d.text(((size - tw) / 2 - bbox[0], (size - th) / 2 - bbox[1]), initial, font=font, fill=(255, 255, 255, 255))

    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(avatar_img, (0, 0), mask)
    return out


def _draw_heart(draw: ImageDraw.ImageDraw, cx: float, cy: float, scale: float, color: tuple[int, int, int, int], width: int) -> None:
    pts: list[tuple[float, float]] = []
    for i in range(65):
        t = (i / 64.0) * 2.0 * math.pi
        px = 16.0 * (math.sin(t) ** 3)
        py = -(13.0 * math.cos(t) - 5.0 * math.cos(2 * t) - 2.0 * math.cos(3 * t) - math.cos(4 * t))
        pts.append((cx + px * scale, cy + py * scale))
    draw.line(pts, fill=color, width=width, joint="curve")


def render_threads_card_pil(seg: SegmentItem, layout: LayoutConfig, *, base_width: int = 920) -> Image.Image:
    """Render one crisp Threads post/comment card as an RGBA PIL Image (920px wide)."""
    ss = 2  # 2x supersampling for clean anti-aliased shapes & text
    w = base_width * ss

    is_dark = layout.card_theme == "dark"
    bg_col = (24, 24, 27, 255) if is_dark else (255, 255, 255, 255)
    fg_col = (244, 244, 245, 255) if is_dark else (20, 20, 20, 255)
    muted_col = (161, 161, 170, 255) if is_dark else (38, 38, 38, 255)
    border_col = (46, 46, 52, 255) if is_dark else (229, 231, 235, 255)

    pad_x = 40 * ss
    pad_top = 32 * ss
    pad_bottom = 30 * ss
    avatar_size = 58 * ss
    header_gap = 22 * ss
    content_w = w - pad_x * 2

    body_font = _load_font("regular", 31 * ss)
    line_height = int(31 * 1.42 * ss)

    scratch = ImageDraw.Draw(Image.new("RGBA", (16, 16)))
    lines = _wrap_text(scratch, seg.raw_text, body_font, content_w)
    text_h = len(lines) * line_height

    attached_img: Image.Image | None = None
    attached_w = 0
    attached_h = 0
    if seg.image_locals:
        p = Path(seg.image_locals[0])
        if p.is_file():
            try:
                with Image.open(p) as raw_im:
                    conv = raw_im.convert("RGBA")
                    if conv.width > 0 and conv.height > 0:
                        max_img_h = 520 * ss
                        scale = min(content_w / conv.width, max_img_h / conv.height)
                        attached_w = max(1, int(conv.width * scale))
                        attached_h = max(1, int(conv.height * scale))
                        attached_img = conv.resize((attached_w, attached_h), Image.Resampling.LANCZOS)
            except Exception:
                attached_img = None

    footer_h = 44 * ss
    total_h = pad_top + avatar_size + header_gap + text_h
    if attached_img is not None:
        total_h += 18 * ss + attached_h
    total_h += 22 * ss + footer_h + pad_bottom

    canvas = Image.new("RGBA", (w, total_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    radius = max(0, min(64, int(layout.card_radius_px))) * ss
    card_box = (1, 1, w - 2, total_h - 2)
    if radius > 0:
        draw.rounded_rectangle(card_box, radius=radius, fill=bg_col, outline=border_col if is_dark else None, width=3 if is_dark else 0)
    else:
        draw.rectangle(card_box, fill=bg_col, outline=border_col if is_dark else None, width=3 if is_dark else 0)

    # 1. Avatar
    av_x = pad_x
    av_y = pad_top
    avatar = _make_avatar(seg, avatar_size)
    canvas.alpha_composite(avatar, (av_x, av_y))

    # 2. Username or privacy pill
    uname_x = av_x + avatar_size + 18 * ss
    if layout.hide_username:
        pill_col = (63, 63, 70, 255) if is_dark else (212, 212, 216, 255)
        pill_w = int(min(240.0, max(120.0, len(seg.username) * 14.0)) * ss)
        draw.rounded_rectangle(
            (uname_x, av_y + 17 * ss, uname_x + pill_w, av_y + 41 * ss),
            radius=12 * ss,
            fill=pill_col,
        )
    else:
        u_font = _load_font("bold", 26 * ss)
        ub = draw.textbbox((0, 0), seg.username, font=u_font)
        uh = ub[3] - ub[1]
        draw.text((uname_x, av_y + (avatar_size - uh) / 2 - ub[1]), seg.username, font=u_font, fill=fg_col)

    # 3. Top-right `@ threads` brand
    brand_font = _load_font("bold_italic", 33 * ss)
    word = "threads"
    wb = draw.textbbox((0, 0), word, font=brand_font)
    word_w = wb[2] - wb[0]
    word_h = wb[3] - wb[1]
    right_x = w - pad_x
    center_y = av_y + avatar_size // 2
    word_x = right_x - word_w
    draw.text((word_x, center_y - word_h / 2 - wb[1]), word, font=brand_font, fill=fg_col)

    gx = word_x - 32 * ss
    gy = center_y
    stroke_w = max(2, int(2.7 * ss))
    draw.arc((gx - 14 * ss, gy - 15 * ss, gx + 14 * ss, gy + 15 * ss), start=25, end=330, fill=fg_col, width=stroke_w)
    draw.ellipse((gx - 6 * ss, gy - 6 * ss, gx + 6 * ss, gy + 8 * ss), outline=fg_col, width=stroke_w)

    # 4. Body text
    cursor_y = av_y + avatar_size + header_gap
    for line in lines:
        if line:
            draw.text((pad_x, cursor_y), line, font=body_font, fill=fg_col)
        cursor_y += line_height

    # 5. Attached image
    if attached_img is not None:
        cursor_y += 18 * ss
        img_x = pad_x + (content_w - attached_w) // 2
        img_mask = Image.new("L", (attached_w, attached_h), 0)
        ImageDraw.Draw(img_mask).rounded_rectangle((0, 0, attached_w - 1, attached_h - 1), radius=16 * ss, fill=255)
        rounded_photo = Image.new("RGBA", (attached_w, attached_h), (0, 0, 0, 0))
        rounded_photo.paste(attached_img, (0, 0), img_mask)
        canvas.alpha_composite(rounded_photo, (img_x, cursor_y))
        draw.rounded_rectangle(
            (img_x, cursor_y, img_x + attached_w - 1, cursor_y + attached_h - 1),
            radius=16 * ss,
            outline=border_col,
            width=max(2, int(1.2 * ss)),
        )
        cursor_y += attached_h

    # 6. Footer action bar (Heart, Reply, Repost, Share)
    fy = total_h - pad_bottom - footer_h // 2
    icon_w = max(2, int(2.3 * ss))
    num_font = _load_font("regular", 23 * ss)
    ax = pad_x

    # Heart
    _draw_heart(draw, ax + 14 * ss, fy - 1 * ss, 0.78 * ss, muted_col, icon_w)
    ax += 38 * ss
    if seg.likes > 0:
        lbl = format_metric(seg.likes)
        nb = draw.textbbox((0, 0), lbl, font=num_font)
        draw.text((ax, fy - (nb[3] - nb[1]) / 2 - nb[1]), lbl, font=num_font, fill=muted_col)
        ax += int(draw.textlength(lbl, font=num_font)) + 34 * ss
    else:
        ax += 26 * ss

    # Reply bubble
    draw.ellipse((ax + 1 * ss, fy - 12 * ss, ax + 25 * ss, fy + 10 * ss), outline=muted_col, width=icon_w)
    draw.line([(ax + 5 * ss, fy + 7 * ss), (ax + 1 * ss, fy + 12 * ss)], fill=muted_col, width=icon_w)
    ax += 36 * ss
    if seg.replies > 0:
        lbl = format_metric(seg.replies)
        nb = draw.textbbox((0, 0), lbl, font=num_font)
        draw.text((ax, fy - (nb[3] - nb[1]) / 2 - nb[1]), lbl, font=num_font, fill=muted_col)
        ax += int(draw.textlength(lbl, font=num_font)) + 34 * ss
    else:
        ax += 26 * ss

    # Repost loop
    draw.rounded_rectangle((ax + 2 * ss, fy - 9 * ss, ax + 26 * ss, fy + 9 * ss), radius=5 * ss, outline=muted_col, width=icon_w)
    draw.line([(ax + 18 * ss, fy - 13 * ss), (ax + 22 * ss, fy - 9 * ss), (ax + 18 * ss, fy - 5 * ss)], fill=muted_col, width=icon_w)
    ax += 38 * ss
    if seg.reposts > 0:
        lbl = format_metric(seg.reposts)
        nb = draw.textbbox((0, 0), lbl, font=num_font)
        draw.text((ax, fy - (nb[3] - nb[1]) / 2 - nb[1]), lbl, font=num_font, fill=muted_col)
        ax += int(draw.textlength(lbl, font=num_font)) + 34 * ss
    else:
        ax += 26 * ss

    # Share plane
    plane_pts = [
        (ax + 2 * ss, fy - 9 * ss),
        (ax + 25 * ss, fy - 9 * ss),
        (ax + 12 * ss, fy + 11 * ss),
        (ax + 9 * ss, fy + 1 * ss),
        (ax + 2 * ss, fy - 9 * ss),
    ]
    draw.line(plane_pts, fill=muted_col, width=icon_w, joint="curve")

    return canvas.resize((base_width, total_h // ss), Image.Resampling.LANCZOS)


def render_cards_for_job_pil(segments: list[SegmentItem], layout: LayoutConfig, cards_dir: Path) -> None:
    """Render all enabled segments to PNG files using pure Pillow (root post always index 0)."""
    cards_dir.mkdir(parents=True, exist_ok=True)
    ordered = ensure_root_first(segments)
    for idx, seg in enumerate(ordered):
        if not seg.enabled:
            continue
        img = render_threads_card_pil(seg, layout, base_width=920)
        out_png = cards_dir / f"{idx:02d}_{seg.seg_id}.png"
        img.save(str(out_png), format="PNG")
        seg.card_png_path = str(out_png)
