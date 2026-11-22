"""Skia-backed Threads V2 card renderer — separate PNG per Post/Comment/Reply with Threads connector lines & 55% sentence chunking."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
import re

import skia

from ...core.models import LayoutConfig, STAGE_BASE_CARD_W_RATIO, STAGE_SAFE_X_PCT, SegmentItem
from ..card_renderer_skia import (
    _build_paragraph,
    _draw_action_bar,
    _draw_avatar,
    _draw_threads_brand,
    _hsv_rgb,
    _load_skia_image,
    _sk_color,
    save_skia_png,
)
from .models import ScrapedThread, TextChunk, ThreadNode

MAX_CARD_ZONE_RATIO = 0.55
DEFAULT_CARD_BASE_WIDTH = 920

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+|\n+")


def split_text_into_sentences(text: str) -> list[str]:
    """Split text cleanly along sentence boundaries and line breaks."""
    cleaned = (text or "").strip()
    if not cleaned:
        return []
    parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(cleaned) if p.strip()]
    return parts or [cleaned]


def _node_as_segment_proxy(node: ThreadNode, text: str) -> SegmentItem:
    """Lightweight adapter so we can reuse `_draw_avatar` and `_draw_action_bar` cleanly."""
    return SegmentItem(
        seg_id=node.node_id,
        is_root_post=(node.role == "root"),
        username=node.username,
        avatar_url=node.avatar_url,
        avatar_local=node.avatar_local,
        raw_text=text,
        spoken_text=text,
        likes=node.likes,
        replies=node.replies_count,
        reposts=node.reposts,
    )


def _draw_author_badge(canvas: skia.Canvas, x: float, center_y: float, is_dark: bool, ss: float) -> float:
    """Draw Threads-style 'Author' pill badge (like Image 1) and return badge width."""
    bg = _sk_color((24, 58, 92, 255) if is_dark else (219, 234, 254, 255))
    fg = _sk_color((96, 165, 250, 255) if is_dark else (37, 99, 235, 255))
    para = _build_paragraph(
        "Author",
        max_width=160.0 * ss,
        font_size=20.0 * ss,
        color=fg,
        font_style=skia.FontStyle(
            skia.FontStyle.kSemiBold_Weight,
            skia.FontStyle.kNormal_Width,
            skia.FontStyle.kUpright_Slant,
        ),
    )
    pad_x = 12.0 * ss
    pad_y = 5.0 * ss
    bw = math.ceil(para.MaxIntrinsicWidth) + pad_x * 2.0
    bh = math.ceil(para.Height) + pad_y * 2.0
    rect = skia.Rect.MakeXYWH(x, center_y - bh * 0.5, bw, bh)
    canvas.drawRRect(skia.RRect.MakeRectXY(rect, 9.0 * ss, 9.0 * ss), skia.Paint(Color=bg, AntiAlias=True))
    para.paint(canvas, x + pad_x, center_y - para.Height * 0.5)
    return bw


def measure_node_card_height(
    node: ThreadNode,
    text: str,
    *,
    has_replies_below: bool = False,
    base_width: int = DEFAULT_CARD_BASE_WIDTH,
) -> int:
    """Measure exact 1x PNG height of a Threads V2 card for a given text without rendering pixels."""
    ss = 2
    w = float(base_width * ss)
    is_reply = node.role == "reply"

    pad_x = 40.0 * ss
    indent_x = (58.0 * ss) if is_reply else 0.0
    pad_top = (22.0 if is_reply else 30.0) * ss
    pad_bottom = (22.0 if is_reply else 28.0) * ss
    avatar_size = (48.0 if is_reply else 58.0) * ss
    header_gap = (12.0 if is_reply else 16.0) * ss
    av_x = pad_x + indent_x
    # When a thread connector line runs below the avatar (comment with replies, or any reply),
    # align body text & action bar under the username so they never overlap the connector line.
    text_x = (av_x + avatar_size + 16.0 * ss) if (is_reply or has_replies_below) else av_x
    content_w = max(120.0 * ss, w - text_x - pad_x)

    cleaned_body = (text or "").strip()
    text_h = 0.0
    if cleaned_body:
        para = _build_paragraph(
            cleaned_body,
            max_width=content_w,
            font_size=(29.0 if is_reply else 31.0) * ss,
            color=skia.ColorWHITE,
            line_height=1.42,
            font_style=skia.FontStyle.Normal(),
        )
        text_h = math.ceil(para.Height)

    footer_h = (38.0 if is_reply else 44.0) * ss
    total_h_f = pad_top + avatar_size + header_gap + text_h + (18.0 * ss) + footer_h + pad_bottom
    total_h_ss = max(2, int(math.ceil(total_h_f)))
    if total_h_ss % 2 != 0:
        total_h_ss += 1
    return max(1, total_h_ss // ss)


def chunk_text_to_fit_height(
    node: ThreadNode,
    text: str,
    *,
    max_png_height: int,
    has_replies_below: bool = False,
    base_width: int = DEFAULT_CARD_BASE_WIDTH,
) -> list[str]:
    """Split text along sentence boundaries so every resulting card PNG fits within `max_png_height`."""
    cleaned = (text or "").strip()
    if not cleaned:
        return [""]

    if measure_node_card_height(node, cleaned, has_replies_below=has_replies_below, base_width=base_width) <= max_png_height:
        return [cleaned]

    sentences = split_text_into_sentences(cleaned)
    chunks: list[str] = []
    current: list[str] = []

    def _flush() -> None:
        if current:
            chunks.append(" ".join(current).strip())
            current.clear()

    for sent in sentences:
        candidate = " ".join([*current, sent]).strip()
        if current and measure_node_card_height(node, candidate, has_replies_below=has_replies_below, base_width=base_width) > max_png_height:
            _flush()

        # Check if a single sentence itself exceeds max_png_height -> word-level split fallback
        if measure_node_card_height(node, sent, has_replies_below=has_replies_below, base_width=base_width) > max_png_height:
            _flush()
            words = sent.split()
            word_buf: list[str] = []
            for w_tok in words:
                w_cand = " ".join([*word_buf, w_tok])
                if word_buf and measure_node_card_height(node, w_cand, has_replies_below=has_replies_below, base_width=base_width) > max_png_height:
                    chunks.append(" ".join(word_buf))
                    word_buf = [w_tok]
                else:
                    word_buf.append(w_tok)
            if word_buf:
                chunks.append(" ".join(word_buf))
        else:
            current.append(sent)

    _flush()
    return chunks or [cleaned]


def render_node_card_skia(
    node: ThreadNode,
    layout: LayoutConfig,
    *,
    text_override: str | None = None,
    has_replies_below: bool = False,
    base_width: int = DEFAULT_CARD_BASE_WIDTH,
) -> skia.Image:
    """Render one crisp Threads V2 card (no embedded media; supports Threads reply connector & Author badge)."""
    ss = 2
    w = float(base_width * ss)
    is_reply = node.role == "reply"
    is_dark = layout.card_theme == "dark"

    bg_col = _sk_color((24, 24, 27, 255) if is_dark else (255, 255, 255, 255))
    fg_col = _sk_color((244, 244, 245, 255) if is_dark else (20, 20, 20, 255))
    muted_col = _sk_color((161, 161, 170, 255) if is_dark else (38, 38, 38, 255))
    border_col = _sk_color((46, 46, 52, 255) if is_dark else (229, 231, 235, 255))
    line_col = _sk_color((72, 72, 82, 255) if is_dark else (203, 213, 225, 255))

    pad_x = 40.0 * ss
    indent_x = (58.0 * ss) if is_reply else 0.0
    pad_top = (22.0 if is_reply else 30.0) * ss
    pad_bottom = (22.0 if is_reply else 28.0) * ss
    avatar_size = (48.0 if is_reply else 58.0) * ss
    header_gap = (12.0 if is_reply else 16.0) * ss
    av_x = pad_x + indent_x
    text_x = (av_x + avatar_size + 16.0 * ss) if (is_reply or has_replies_below) else av_x
    content_w = max(120.0 * ss, w - text_x - pad_x)

    cleaned_body = (node.raw_text if text_override is None else text_override).strip()
    body_para: skia.textlayout.Paragraph | None = None
    text_h = 0.0
    if cleaned_body:
        body_para = _build_paragraph(
            cleaned_body,
            max_width=content_w,
            font_size=(29.0 if is_reply else 31.0) * ss,
            color=fg_col,
            line_height=1.42,
            font_style=skia.FontStyle.Normal(),
        )
        text_h = math.ceil(body_para.Height)

    footer_h = (38.0 if is_reply else 44.0) * ss
    total_h_f = pad_top + avatar_size + header_gap + text_h + (18.0 * ss) + footer_h + pad_bottom
    total_h_ss = max(2, int(math.ceil(total_h_f)))
    if total_h_ss % 2 != 0:
        total_h_ss += 1

    surface = skia.Surface(int(w), total_h_ss)
    canvas = surface.getCanvas()
    canvas.clear(skia.Color4f(0.0, 0.0, 0.0, 0.0))

    # Card background + seamless border (flatten connected top/bottom seams so comment + replies fuse cleanly)
    radius = float(max(0, min(64, int(layout.card_radius_px))) * ss)
    top_connected = is_reply
    bottom_connected = has_replies_below
    r_top = 0.0 if top_connected else radius
    r_bot = 0.0 if bottom_connected else radius

    top_inset = 0.0 if top_connected else 1.0
    bot_inset = 0.0 if bottom_connected else 1.0
    card_rect = skia.Rect.MakeLTRB(1.0, top_inset, w - 1.0, float(total_h_ss) - bot_inset)
    bg_paint = skia.Paint(Color=bg_col, AntiAlias=True, Style=skia.Paint.kFill_Style)
    if r_top > 0.5 or r_bot > 0.5:
        rrect = skia.RRect()
        rrect.setRectRadii(
            card_rect,
            [
                skia.Point(r_top, r_top),
                skia.Point(r_top, r_top),
                skia.Point(r_bot, r_bot),
                skia.Point(r_bot, r_bot),
            ],
        )
        canvas.drawRRect(rrect, bg_paint)
    else:
        canvas.drawRect(card_rect, bg_paint)

    border_paint = skia.Paint(
        Color=border_col,
        AntiAlias=True,
        Style=skia.Paint.kStroke_Style,
        StrokeWidth=1.5 * ss,
    )
    if not top_connected and not bottom_connected:
        if radius > 0.5:
            canvas.drawRRect(skia.RRect.MakeRectXY(card_rect, radius, radius), border_paint)
        else:
            canvas.drawRect(card_rect, border_paint)
    else:
        # Draw outer edges only (skip horizontal seam between parent comment and reply)
        canvas.drawLine(1.0, top_inset, 1.0, float(total_h_ss) - bot_inset, border_paint)
        canvas.drawLine(w - 1.0, top_inset, w - 1.0, float(total_h_ss) - bot_inset, border_paint)
        if not top_connected:
            canvas.drawLine(1.0, top_inset, w - 1.0, top_inset, border_paint)
        if not bottom_connected:
            canvas.drawLine(1.0, float(total_h_ss) - bot_inset, w - 1.0, float(total_h_ss) - bot_inset, border_paint)

    # Threads-style connector lines (like Image 1)
    conn_paint = skia.Paint(
        Color=line_col,
        AntiAlias=True,
        Style=skia.Paint.kStroke_Style,
        StrokeWidth=2.5 * ss,
        StrokeCap=skia.Paint.kRound_Cap,
    )
    parent_av_cx = pad_x + (58.0 * ss) * 0.5
    av_y = pad_top
    av_cx = av_x + avatar_size * 0.5
    av_cy = av_y + avatar_size * 0.5

    if is_reply:
        # Curved elbow from top edge (parent avatar column) into this reply's avatar
        elbow = skia.Path()
        elbow.moveTo(parent_av_cx, 0.0)
        elbow.lineTo(parent_av_cx, av_cy - 14.0 * ss)
        elbow.quadTo(parent_av_cx, av_cy, parent_av_cx + 14.0 * ss, av_cy)
        elbow.lineTo(av_x - 8.0 * ss, av_cy)
        canvas.drawPath(elbow, conn_paint)
        if has_replies_below:
            canvas.drawLine(av_cx, av_y + avatar_size + 8.0 * ss, av_cx, float(total_h_ss), conn_paint)
    elif has_replies_below:
        # Vertical stub downward from parent avatar toward the first reply below
        canvas.drawLine(av_cx, av_y + avatar_size + 8.0 * ss, av_cx, float(total_h_ss), conn_paint)

    seg_proxy = _node_as_segment_proxy(node, cleaned_body)

    # 1. Avatar
    _draw_avatar(canvas, seg_proxy, av_x, av_y, avatar_size)

    # 2. Username + optional Author badge
    uname_x = av_x + avatar_size + 16.0 * ss
    badge_reserve = (130.0 * ss) if (node.is_author and node.role != "root") else 0.0
    brand_reserve = (220.0 * ss) if not is_reply else (40.0 * ss)
    uname_end_x = uname_x

    if layout.hide_username:
        pill_col = _sk_color((63, 63, 70, 255) if is_dark else (212, 212, 216, 255))
        pill_w = min(220.0, max(110.0, len(node.username) * 13.0)) * ss
        pill_rect = skia.Rect.MakeXYWH(uname_x, av_cy - 12.0 * ss, pill_w, 24.0 * ss)
        canvas.drawRRect(skia.RRect.MakeRectXY(pill_rect, 12.0 * ss, 12.0 * ss), skia.Paint(Color=pill_col, AntiAlias=True))
        uname_end_x = uname_x + pill_w
    else:
        uname_max_w = max(80.0 * ss, w - uname_x - brand_reserve - badge_reserve)
        uname_para = _build_paragraph(
            node.username,
            max_width=uname_max_w,
            font_size=(24.0 if is_reply else 26.0) * ss,
            color=fg_col,
            font_style=skia.FontStyle(
                skia.FontStyle.kSemiBold_Weight,
                skia.FontStyle.kNormal_Width,
                skia.FontStyle.kUpright_Slant,
            ),
        )
        uname_para.paint(canvas, uname_x, av_cy - uname_para.Height * 0.5)
        uname_end_x = uname_x + min(uname_max_w, math.ceil(uname_para.MaxIntrinsicWidth))

    if node.is_author and node.role != "root":
        _draw_author_badge(canvas, uname_end_x + 14.0 * ss, av_cy, is_dark, float(ss))

    # 3. Top-right `@ threads` brand (only on root & top-level comments)
    if not is_reply:
        _draw_threads_brand(canvas, w - pad_x, av_cy, fg_col, float(ss))

    # 4. Body text (indented cleanly to `text_x` so connector line never crosses text)
    cursor_y = av_y + avatar_size + header_gap
    if body_para is not None:
        body_para.paint(canvas, text_x, cursor_y)

    # 5. Footer action bar (aligned with `text_x` so connector line never crosses heart icon)
    fy = float(total_h_ss) - pad_bottom - footer_h * 0.5
    _draw_action_bar(canvas, text_x, fy, seg_proxy, muted_col, float(ss))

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


def render_thread_cards_v2(
    thread: ScrapedThread,
    layout: LayoutConfig,
    cards_dir: Path,
    *,
    canvas_w: int = 1080,
    canvas_h: int = 1920,
    max_card_zone_ratio: float = MAX_CARD_ZONE_RATIO,
    base_width: int = DEFAULT_CARD_BASE_WIDTH,
) -> None:
    """Render separated PNG cards for root, every selected comment, and every visible reply.

    Automatically splits overly long cards into sentence-aligned chunks so no single card exceeds
    `max_card_zone_ratio` (default 55%) of `canvas_h`.
    """
    cards_dir.mkdir(parents=True, exist_ok=True)
    max_w_pct = 100.0 - 2.0 * STAGE_SAFE_X_PCT
    card_w_pct = max(15.0, min(max_w_pct, STAGE_BASE_CARD_W_RATIO * float(layout.card_scale_pct)))
    display_card_w = max(64.0, float(canvas_w) * card_w_pct / 100.0)
    max_display_h = float(canvas_h) * float(max_card_zone_ratio)
    max_png_h = max(160, int(max_display_h * (float(base_width) / display_card_w)))

    def _render_node(node: ThreadNode, *, has_replies_below: bool) -> None:
        if not node.enabled:
            node.chunks = []
            return

        # Preserve pre-normalized spoken_text alignment when splitting
        raw_parts = chunk_text_to_fit_height(
            node,
            node.raw_text,
            max_png_height=max_png_h,
            has_replies_below=has_replies_below,
            base_width=base_width,
        )
        # If there's only 1 chunk, preserve exact normalized spoken_text; otherwise split spoken_text proportionally
        if len(raw_parts) == 1:
            spoken_parts = [node.spoken_text or raw_parts[0]]
        else:
            spoken_sentences = split_text_into_sentences(node.spoken_text or node.raw_text)
            if len(spoken_sentences) == len(raw_parts):
                spoken_parts = spoken_sentences
            else:
                spoken_parts = list(raw_parts)

        rendered_chunks: list[TextChunk] = []
        for idx, (raw_part, spoken_part) in enumerate(zip(raw_parts, spoken_parts)):
            chunk_id = node.node_id if len(raw_parts) == 1 else f"{node.node_id}_p{idx + 1:02d}"
            img = render_node_card_skia(
                node,
                layout,
                text_override=raw_part,
                has_replies_below=has_replies_below and (idx == len(raw_parts) - 1),
                base_width=base_width,
            )
            out_png = cards_dir / f"{chunk_id}.png"
            save_skia_png(img, out_png)

            # Reuse previously synthesized audio path/duration if chunk_id matches
            prev = next((c for c in node.chunks if c.chunk_id == chunk_id), None)
            rendered_chunks.append(
                TextChunk(
                    chunk_id=chunk_id,
                    raw_text=raw_part,
                    spoken_text=spoken_part,
                    card_png_path=str(out_png),
                    card_w=int(img.width()),
                    card_h=int(img.height()),
                    audio_path=prev.audio_path if prev else "",
                    audio_duration_sec=prev.audio_duration_sec if prev else 0.0,
                )
            )
        node.chunks = rendered_chunks

    _render_node(thread.root, has_replies_below=False)
    for cmt in thread.selected_comments():
        if not cmt.enabled:
            cmt.chunks = []
            continue
        enabled_replies = [r for r in cmt.children if r.enabled]
        _render_node(cmt, has_replies_below=len(enabled_replies) > 0)
        for r_idx, rep in enumerate(enabled_replies):
            _render_node(rep, has_replies_below=(r_idx < len(enabled_replies) - 1))
