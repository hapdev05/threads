"""Skia-backed Threads post/comment card renderer with native color emoji & zero Qt dependency.

Uses `skia.textlayout.ParagraphBuilder` (HarfBuzz + ICU + FontCollection) for proper
Vietnamese Unicode shaping, font fallback to system color emoji fonts (Apple Color Emoji /
Segoe UI Emoji / Noto Color Emoji), ZWJ emoji sequences, and 2x supersampled rendering.
"""
from __future__ import annotations

import colorsys
import hashlib
import math
from pathlib import Path
import threading

import skia

from ..core.models import LayoutConfig, SegmentItem, ensure_root_first

_THREAD_LOCAL = threading.local()

_CARD_FONT_FAMILIES = [
    "Helvetica Neue",
    "SF Pro Text",
    "Segoe UI",
    "Arial",
    "DejaVu Sans",
    "Apple Color Emoji",
    "Segoe UI Emoji",
    "Noto Color Emoji",
]


def _get_text_env() -> tuple[skia.textlayout.FontCollection, skia.Unicode]:
    """Return a thread-local (FontCollection, Unicode) pair for safe concurrent rendering."""
    env = getattr(_THREAD_LOCAL, "text_env", None)
    if env is None:
        fc = skia.textlayout.FontCollection()
        fc.setDefaultFontManager(skia.FontMgr.RefDefault())
        uni = skia.Unicode.ICU_Make()
        env = (fc, uni)
        _THREAD_LOCAL.text_env = env
    return env


def format_metric(n: int) -> str:
    if n >= 1_000_000:
        v = n / 1_000_000.0
        return f"{v:.1f}M".replace(".0M", "M")
    if n >= 1_000:
        v = n / 1_000.0
        return f"{v:.1f}K".replace(".0K", "K")
    return str(max(0, n))


def _sk_color(rgba: tuple[int, int, int, int]) -> int:
    return skia.Color(rgba[0], rgba[1], rgba[2], rgba[3])


def _hsv_rgb(h_deg: int, s_255: int, v_255: int) -> tuple[int, int, int]:
    r, g, b = colorsys.hsv_to_rgb((h_deg % 360) / 360.0, s_255 / 255.0, v_255 / 255.0)
    return int(r * 255), int(g * 255), int(b * 255)


def _load_skia_image(path_str: str) -> skia.Image | None:
    if not path_str:
        return None
    p = Path(path_str)
    if not p.is_file():
        return None
    try:
        data = skia.Data.MakeFromFileName(str(p))
        if data is None:
            return None
        img = skia.Image.MakeFromEncoded(data)
        if img is None or img.width() <= 0 or img.height() <= 0:
            return None
        return img
    except Exception:
        return None


def _build_paragraph(
    text: str,
    *,
    max_width: float,
    font_size: float,
    color: int,
    line_height: float | None = None,
    font_style: skia.FontStyle | None = None,
    families: list[str] | None = None,
) -> skia.textlayout.Paragraph:
    fc, uni = _get_text_env()
    ts = skia.textlayout.TextStyle()
    ts.setColor(color)
    ts.setFontSize(float(font_size))
    ts.setFontFamilies(families or _CARD_FONT_FAMILIES)
    if font_style is not None:
        ts.setFontStyle(font_style)
    if line_height is not None:
        ts.setHeight(float(line_height))
        ts.setHeightOverride(True)

    ps = skia.textlayout.ParagraphStyle()
    ps.setTextStyle(ts)

    pb = skia.textlayout.ParagraphBuilder.make(ps, fc, uni)
    pb.pushStyle(ts)
    pb.addText(text)
    pb.pop()
    para = pb.Build()
    para.layout(float(max_width))
    return para


def _draw_avatar(canvas: skia.Canvas, seg: SegmentItem, x: float, y: float, size: float) -> None:
    rect = skia.Rect.MakeXYWH(x, y, size, size)
    circle = skia.Path()
    circle.addOval(rect)

    canvas.save()
    canvas.clipPath(circle, doAntiAlias=True)

    avatar_img = _load_skia_image(seg.avatar_local)
    if avatar_img is not None:
        iw, ih = float(avatar_img.width()), float(avatar_img.height())
        # Center-crop ("cover") into square avatar bounds
        side = min(iw, ih)
        sx = (iw - side) * 0.5
        sy = (ih - side) * 0.5
        src = skia.Rect.MakeXYWH(sx, sy, side, side)
        sampling = skia.SamplingOptions(skia.CubicResampler.CatmullRom())
        paint = skia.Paint(AntiAlias=True)
        canvas.drawImageRect(avatar_img, src, rect, sampling, paint)
    else:
        h_bytes = hashlib.md5(seg.username.encode("utf-8")).digest()
        c1 = _hsv_rgb(h_bytes[0] % 360, 155, 215)
        c2 = _hsv_rgb((h_bytes[0] + 48) % 360, 175, 165)
        shader = skia.GradientShader.MakeLinear(
            points=[(x, y), (x + size, y + size)],
            colors=[skia.Color(c1[0], c1[1], c1[2], 255), skia.Color(c2[0], c2[1], c2[2], 255)],
        )
        grad_paint = skia.Paint(AntiAlias=True, Shader=shader)
        canvas.drawRect(rect, grad_paint)

        initial = (seg.username[:1] or "T").upper()
        para = _build_paragraph(
            initial,
            max_width=size,
            font_size=size * 0.44,
            color=skia.Color(255, 255, 255, 255),
            font_style=skia.FontStyle.Bold(),
        )
        tw = min(size, para.MaxIntrinsicWidth)
        th = para.Height
        para.paint(canvas, x + (size - tw) * 0.5, y + (size - th) * 0.5)

    canvas.restore()


def _draw_threads_brand(
    canvas: skia.Canvas,
    right_x: float,
    center_y: float,
    color: int,
    ss: float,
) -> None:
    word_para = _build_paragraph(
        "threads",
        max_width=320.0 * ss,
        font_size=33.0 * ss,
        color=color,
        font_style=skia.FontStyle.BoldItalic(),
    )
    word_w = word_para.MaxIntrinsicWidth
    word_h = word_para.Height
    word_x = right_x - word_w
    word_para.paint(canvas, word_x, center_y - word_h * 0.5)

    # Spiral `@` emblem left of `threads`
    gx = word_x - 36.0 * ss
    gy = center_y
    pen = skia.Paint(
        Color=color,
        AntiAlias=True,
        Style=skia.Paint.kStroke_Style,
        StrokeWidth=2.7 * ss,
        StrokeCap=skia.Paint.kRound_Cap,
        StrokeJoin=skia.Paint.kRound_Join,
    )

    outer = skia.Path()
    outer.arcTo(skia.Rect.MakeXYWH(gx - 14.0 * ss, gy - 15.0 * ss, 28.0 * ss, 30.0 * ss), 30.0, 295.0, True)
    canvas.drawPath(outer, pen)

    inner = skia.Path()
    inner.addOval(skia.Rect.MakeXYWH(gx - 6.2 * ss, gy - 6.2 * ss, 12.4 * ss, 14.4 * ss))
    canvas.drawPath(inner, pen)

    tail = skia.Path()
    tail.arcTo(skia.Rect.MakeXYWH(gx - 2.0 * ss, gy - 6.0 * ss, 15.0 * ss, 15.0 * ss), -95.0, 180.0, True)
    canvas.drawPath(tail, pen)


def _draw_action_bar(
    canvas: skia.Canvas,
    start_x: float,
    cy: float,
    seg: SegmentItem,
    color: int,
    ss: float,
) -> None:
    stroke_paint = skia.Paint(
        Color=color,
        AntiAlias=True,
        Style=skia.Paint.kStroke_Style,
        StrokeWidth=2.3 * ss,
        StrokeCap=skia.Paint.kRound_Cap,
        StrokeJoin=skia.Paint.kRound_Join,
    )

    def _draw_metric(mx: float, label: str) -> float:
        p = _build_paragraph(
            label,
            max_width=240.0 * ss,
            font_size=23.0 * ss,
            color=color,
            font_style=skia.FontStyle.Normal(),
        )
        p.paint(canvas, mx, cy - p.Height * 0.5)
        return mx + p.MaxIntrinsicWidth

    x = start_x

    # 1. Heart (smooth cubic Bezier)
    heart = skia.Path()
    heart.moveTo(x + 14.0 * ss, cy + 11.0 * ss)
    heart.cubicTo(x + 2.0 * ss, cy + 3.0 * ss, x - 2.0 * ss, cy - 8.0 * ss, x + 7.0 * ss, cy - 11.0 * ss)
    heart.cubicTo(x + 11.0 * ss, cy - 12.0 * ss, x + 14.0 * ss, cy - 8.0 * ss, x + 14.0 * ss, cy - 6.0 * ss)
    heart.cubicTo(x + 14.0 * ss, cy - 8.0 * ss, x + 17.0 * ss, cy - 12.0 * ss, x + 21.0 * ss, cy - 11.0 * ss)
    heart.cubicTo(x + 30.0 * ss, cy - 8.0 * ss, x + 26.0 * ss, cy + 3.0 * ss, x + 14.0 * ss, cy + 11.0 * ss)
    canvas.drawPath(heart, stroke_paint)
    x += 38.0 * ss
    if seg.likes > 0:
        x = _draw_metric(x, format_metric(seg.likes)) + 34.0 * ss
    else:
        x += 26.0 * ss

    # 2. Reply bubble
    bubble = skia.Path()
    bubble.addOval(skia.Rect.MakeXYWH(x + 1.0 * ss, cy - 12.0 * ss, 24.0 * ss, 22.0 * ss))
    bubble.moveTo(x + 4.0 * ss, cy + 7.0 * ss)
    bubble.lineTo(x + 1.0 * ss, cy + 12.0 * ss)
    canvas.drawPath(bubble, stroke_paint)
    x += 36.0 * ss
    if seg.replies > 0:
        x = _draw_metric(x, format_metric(seg.replies)) + 34.0 * ss
    else:
        x += 26.0 * ss

    # 3. Repost loop
    repost = skia.Path()
    repost.addRRect(
        skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(x + 2.0 * ss, cy - 9.0 * ss, 24.0 * ss, 18.0 * ss), 5.0 * ss, 5.0 * ss)
    )
    repost.moveTo(x + 18.0 * ss, cy - 13.0 * ss)
    repost.lineTo(x + 22.0 * ss, cy - 9.0 * ss)
    repost.lineTo(x + 18.0 * ss, cy - 5.0 * ss)
    canvas.drawPath(repost, stroke_paint)
    x += 38.0 * ss
    if seg.reposts > 0:
        x = _draw_metric(x, format_metric(seg.reposts)) + 34.0 * ss
    else:
        x += 26.0 * ss

    # 4. Share paper plane
    plane = skia.Path()
    plane.moveTo(x + 2.0 * ss, cy - 9.0 * ss)
    plane.lineTo(x + 25.0 * ss, cy - 9.0 * ss)
    plane.lineTo(x + 12.0 * ss, cy + 11.0 * ss)
    plane.lineTo(x + 9.0 * ss, cy + 1.0 * ss)
    plane.close()
    canvas.drawPath(plane, stroke_paint)


def render_threads_card_skia(
    seg: SegmentItem,
    layout: LayoutConfig,
    *,
    base_width: int = 920,
) -> skia.Image:
    """Render one crisp Threads post/comment card as an RGBA Skia Image (`base_width` px wide)."""
    ss = 2  # 2x supersampling for crisp anti-aliased text, emoji bitmaps, and rounded paths
    w = float(base_width * ss)

    is_dark = layout.card_theme == "dark"
    bg_col = _sk_color((24, 24, 27, 255) if is_dark else (255, 255, 255, 255))
    fg_col = _sk_color((244, 244, 245, 255) if is_dark else (20, 20, 20, 255))
    muted_col = _sk_color((161, 161, 170, 255) if is_dark else (38, 38, 38, 255))
    border_col = _sk_color((46, 46, 52, 255) if is_dark else (229, 231, 235, 255))

    pad_x = 40.0 * ss
    pad_top = 32.0 * ss
    pad_bottom = 30.0 * ss
    avatar_size = 58.0 * ss
    header_gap = 22.0 * ss
    content_w = w - pad_x * 2.0

    # Measure wrapped body text with SkParagraph (auto-shapes Vietnamese + color emojis + ZWJ)
    cleaned_body = (seg.raw_text or "").strip()
    body_para: skia.textlayout.Paragraph | None = None
    text_h = 0.0
    if cleaned_body:
        body_para = _build_paragraph(
            cleaned_body,
            max_width=content_w,
            font_size=31.0 * ss,
            color=fg_col,
            line_height=1.42,
            font_style=skia.FontStyle.Normal(),
        )
        text_h = math.ceil(body_para.Height)

    # Optional attached image
    attached_img: skia.Image | None = None
    attached_w = 0.0
    attached_h = 0.0
    if seg.image_locals:
        loaded = _load_skia_image(seg.image_locals[0])
        if loaded is not None:
            max_img_h = 520.0 * ss
            scale = min(content_w / float(loaded.width()), max_img_h / float(loaded.height()))
            attached_w = float(max(1, int(round(loaded.width() * scale))))
            attached_h = float(max(1, int(round(loaded.height() * scale))))
            attached_img = loaded

    footer_h = 44.0 * ss
    total_h_f = pad_top + avatar_size + header_gap + text_h
    if attached_img is not None:
        total_h_f += 18.0 * ss + attached_h
    total_h_f += 22.0 * ss + footer_h + pad_bottom
    total_h_ss = max(2, int(math.ceil(total_h_f)))
    if total_h_ss % 2 != 0:
        total_h_ss += 1

    surface = skia.Surface(int(w), total_h_ss)
    canvas = surface.getCanvas()
    canvas.clear(skia.Color4f(0.0, 0.0, 0.0, 0.0))

    # Card background + border
    radius = float(max(0, min(64, int(layout.card_radius_px))) * ss)
    card_rect = skia.Rect.MakeLTRB(1.0, 1.0, w - 1.0, float(total_h_ss) - 1.0)
    card_rrect = skia.RRect.MakeRectXY(card_rect, radius, radius)

    bg_paint = skia.Paint(Color=bg_col, AntiAlias=True, Style=skia.Paint.kFill_Style)
    if radius > 0.5:
        canvas.drawRRect(card_rrect, bg_paint)
    else:
        canvas.drawRect(card_rect, bg_paint)

    if is_dark:
        border_paint = skia.Paint(
            Color=border_col,
            AntiAlias=True,
            Style=skia.Paint.kStroke_Style,
            StrokeWidth=1.5 * ss,
        )
        if radius > 0.5:
            canvas.drawRRect(card_rrect, border_paint)
        else:
            canvas.drawRect(card_rect, border_paint)

    # 1. Avatar
    av_x = pad_x
    av_y = pad_top
    _draw_avatar(canvas, seg, av_x, av_y, avatar_size)

    # 2. Username or privacy pill
    uname_x = av_x + avatar_size + 18.0 * ss
    if layout.hide_username:
        pill_col = _sk_color((63, 63, 70, 255) if is_dark else (212, 212, 216, 255))
        pill_w = min(240.0, max(120.0, len(seg.username) * 14.0)) * ss
        pill_rect = skia.Rect.MakeXYWH(uname_x, av_y + 17.0 * ss, pill_w, 24.0 * ss)
        pill_paint = skia.Paint(Color=pill_col, AntiAlias=True)
        canvas.drawRRect(skia.RRect.MakeRectXY(pill_rect, 12.0 * ss, 12.0 * ss), pill_paint)
    else:
        uname_max_w = max(80.0, w - uname_x - 240.0 * ss)
        uname_para = _build_paragraph(
            seg.username,
            max_width=uname_max_w,
            font_size=26.0 * ss,
            color=fg_col,
            font_style=skia.FontStyle(skia.FontStyle.kSemiBold_Weight, skia.FontStyle.kNormal_Width, skia.FontStyle.kUpright_Slant),
        )
        uname_para.paint(canvas, uname_x, av_y + (avatar_size - uname_para.Height) * 0.5)

    # 3. Top-right `@ threads` brand
    _draw_threads_brand(canvas, w - pad_x, av_y + avatar_size * 0.5, fg_col, float(ss))

    # 4. Body text
    cursor_y = av_y + avatar_size + header_gap
    if body_para is not None:
        body_para.paint(canvas, pad_x, cursor_y)
        cursor_y += text_h

    # 5. Attached photo / chat screenshot
    if attached_img is not None:
        cursor_y += 18.0 * ss
        img_x = pad_x + (content_w - attached_w) * 0.5
        img_rect = skia.Rect.MakeXYWH(img_x, cursor_y, attached_w, attached_h)
        img_rrect = skia.RRect.MakeRectXY(img_rect, 16.0 * ss, 16.0 * ss)

        canvas.save()
        canvas.clipRRect(img_rrect, doAntiAlias=True)
        canvas.drawImageRect(
            attached_img,
            img_rect,
            skia.SamplingOptions(skia.CubicResampler.CatmullRom()),
            skia.Paint(AntiAlias=True),
        )
        canvas.restore()

        img_border_paint = skia.Paint(
            Color=border_col,
            AntiAlias=True,
            Style=skia.Paint.kStroke_Style,
            StrokeWidth=1.2 * ss,
        )
        canvas.drawRRect(img_rrect, img_border_paint)
        cursor_y += attached_h

    # 6. Footer action bar
    fy = float(total_h_ss) - pad_bottom - footer_h * 0.5
    _draw_action_bar(canvas, pad_x, fy, seg, muted_col, float(ss))

    hi_img = surface.makeImageSnapshot()
    out_w = int(base_width)
    out_h = max(1, total_h_ss // ss)
    out_surface = skia.Surface(out_w, out_h)
    out_canvas = out_surface.getCanvas()
    out_canvas.clear(skia.Color4f(0.0, 0.0, 0.0, 0.0))
    out_canvas.drawImageRect(
        hi_img,
        skia.Rect.MakeWH(float(out_w), float(out_h)),
        skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear),
        skia.Paint(AntiAlias=True),
    )
    return out_surface.makeImageSnapshot()


def save_skia_png(img: skia.Image, out_path: Path) -> None:
    data = img.encodeToData(skia.EncodedImageFormat.kPNG, 100)
    if data is None:
        raise RuntimeError(f"Skia không thể mã hóa PNG: {out_path}")
    out_path.write_bytes(bytes(data))


def render_cards_for_job_skia(segments: list[SegmentItem], layout: LayoutConfig, cards_dir: Path) -> None:
    """Render all enabled segments to PNG files using Skia (root post always index 0)."""
    cards_dir.mkdir(parents=True, exist_ok=True)
    ordered = ensure_root_first(segments)
    for idx, seg in enumerate(ordered):
        if not seg.enabled:
            continue
        img = render_threads_card_skia(seg, layout, base_width=920)
        out_png = cards_dir / f"{idx:02d}_{seg.seg_id}.png"
        save_skia_png(img, out_png)
        seg.card_png_path = str(out_png)
