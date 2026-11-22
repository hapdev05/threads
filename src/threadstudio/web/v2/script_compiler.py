"""Declarative Timeline Script Compiler for Web Threads V2.

Computes exact timestamps and pixel coordinates from a ThreadNode tree and outputs a single
flat `TimelineScript` (`items: list[TimelineItem]`) where array order defines z-layering.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from ...core.models import LayoutConfig, STAGE_BASE_CARD_W_RATIO, STAGE_SAFE_X_PCT, solve_stage_layout_px
from .card_renderer import DEFAULT_CARD_BASE_WIDTH, MAX_CARD_ZONE_RATIO
from .models import MediaAsset, ScrapedThread, TextChunk, ThreadNode, TimelineItem, TimelineScript

CANVAS_W = 1080
CANVAS_H = 1920
DEFAULT_FPS = 30
IMAGE_SLIDE_DURATION_SEC = 1.5
MIN_NODE_DISPLAY_DURATION_SEC = 1.5
MAX_SHOWCASE_HEIGHT_RATIO = 0.75
REPLY_STACK_GAP_PX = 0


@dataclass(frozen=True)
class CompilerOptions:
    """Configuration inputs for compiling a ScrapedThread into a flat TimelineScript."""

    layout: LayoutConfig
    canvas_w: int = CANVAS_W
    canvas_h: int = CANVAS_H
    fps: int = DEFAULT_FPS
    fallback_sub_video_enabled: bool = True
    fallback_sub_video_path: str = ""
    fallback_sub_video_paths: tuple[str, ...] = ()
    bg_video_path: str = ""
    bgm_path: str = ""
    bgm_volume: float = 0.0
    sfx_path: str = ""
    sfx_volume: float = 0.0
    sfx_duration_sec: float = 0.0
    sfx_pool: tuple[tuple[str, float], ...] = ()
    image_slide_duration_sec: float = IMAGE_SLIDE_DURATION_SEC
    min_node_duration_sec: float = MIN_NODE_DISPLAY_DURATION_SEC
    max_card_zone_ratio: float = MAX_CARD_ZONE_RATIO
    max_showcase_height_ratio: float = MAX_SHOWCASE_HEIGHT_RATIO


@dataclass
class _ActiveCardSlot:
    """Internal mutable tracker for a card item whose duration extends through child replies."""

    item: TimelineItem
    bottom_y: int


def _even(n: float, minimum: int = 2) -> int:
    val = max(minimum, int(round(n)))
    return val if val % 2 == 0 else val - 1


def _display_card_size(chunk: TextChunk, target_card_w: int) -> tuple[int, int]:
    orig_w = max(1, int(chunk.card_w or DEFAULT_CARD_BASE_WIDTH))
    orig_h = max(1, int(chunk.card_h or 260))
    scaled_h = _even(orig_h * (float(target_card_w) / float(orig_w)), minimum=32)
    return _even(target_card_w, minimum=64), scaled_h


def _showcase_rect(canvas_w: int, canvas_h: int, max_ratio: float) -> tuple[int, int, int, int]:
    """Up to 75% screen height centered showcase box (ignores auto-fit and overlays cards)."""
    margin_x = 40
    w = _even(canvas_w - margin_x * 2, minimum=64)
    h = _even(canvas_h * max_ratio, minimum=64)
    x = max(0, (canvas_w - w) // 2)
    y = max(0, (canvas_h - h) // 2)
    return x, y, w, h


def _ensure_chunks(node: ThreadNode) -> list[TextChunk]:
    if node.chunks:
        return node.chunks
    return [
        TextChunk(
            chunk_id=node.node_id,
            raw_text=node.raw_text,
            spoken_text=node.spoken_text or node.raw_text,
            card_png_path="",
            card_w=DEFAULT_CARD_BASE_WIDTH,
            card_h=260,
            audio_path="",
            audio_duration_sec=2.0,
        )
    ]


def _precompute_cluster_box(
    parent: ThreadNode,
    replies: Sequence[ThreadNode],
    layout: LayoutConfig,
    *,
    canvas_w: int,
    canvas_h: int,
    max_card_zone_h: int,
) -> tuple[int, int, int, tuple[int, int, int, int]]:
    """Pre-compute (card_left, card_top, card_w, sub_video_rect) for a comment + its replies.

    Measures the combined height of parent + visible replies (clamped at 55% screen height)
    so auto-fit places the Sub-Video region cleanly below the cluster without overlapping.
    """
    max_w_pct = 100.0 - 2.0 * STAGE_SAFE_X_PCT
    card_w_pct = max(15.0, min(max_w_pct, STAGE_BASE_CARD_W_RATIO * float(layout.card_scale_pct)))
    base_card_w = _even(canvas_w * card_w_pct / 100.0, minimum=64)

    parent_chunks = _ensure_chunks(parent)
    parent_max_h = max(_display_card_size(ch, base_card_w)[1] for ch in parent_chunks)

    total_stack_h = parent_max_h
    for rep in replies:
        rep_chunks = _ensure_chunks(rep)
        rep_max_h = max(_display_card_size(ch, base_card_w)[1] for ch in rep_chunks)
        total_stack_h += REPLY_STACK_GAP_PX + rep_max_h

    bounded_h = min(total_stack_h, max_card_zone_h)
    solved = solve_stage_layout_px(
        layout,
        base_card_w,
        max(64, bounded_h),
        canvas_w=canvas_w,
        canvas_h=canvas_h,
    )
    # Keep card_top inside safe zone so the full 55% card region never overflows canvas bottom
    card_top = min(solved.card_top, max(40, canvas_h - max_card_zone_h - 40))
    cluster_bottom = card_top + bounded_h
    sub_rect = (solved.sub_left, solved.sub_top, solved.sub_w, solved.sub_h)

    # For real post/comment/reply media during TTS (`Images[0]`), expand into the full available
    # space below the card cluster (up to 75% screen height) so portrait screenshots & photos are large and readable.
    safe_bottom = 44
    media_top = min(canvas_h - 120, cluster_bottom + 24)
    avail_h = max(120, canvas_h - safe_bottom - media_top)
    max_media_h = _even(canvas_h * MAX_SHOWCASE_HEIGHT_RATIO, minimum=120)
    media_h = _even(min(avail_h, max_media_h), minimum=120)
    media_w = _even(canvas_w - 80, minimum=120)
    media_x = max(0, (canvas_w - media_w) // 2)
    media_rect = (media_x, media_top, media_w, media_h)

    return solved.card_left, card_top, solved.card_w, sub_rect, media_rect


def compile_timeline_script(
    thread: ScrapedThread,
    options: CompilerOptions,
) -> TimelineScript:
    """Compile a ScrapedThread tree into a flat, standalone TimelineScript."""
    canvas_w = int(options.canvas_w)
    canvas_h = int(options.canvas_h)
    max_card_zone_h = _even(canvas_h * float(options.max_card_zone_ratio), minimum=200)
    show_x, show_y, show_w, show_h = _showcase_rect(canvas_w, canvas_h, options.max_showcase_height_ratio)

    # SFX pool: rotate/vary across transitions (omitted completely if volume <= 0 or no valid SFX)
    sfx_entries: list[tuple[str, float]] = [
        (p, float(d)) for p, d in options.sfx_pool if p and float(d) > 0.0
    ]
    if not sfx_entries and options.sfx_path and float(options.sfx_duration_sec) > 0.0:
        sfx_entries = [(options.sfx_path, float(options.sfx_duration_sec))]
    sfx_active = bool(sfx_entries and float(options.sfx_volume) > 0.0)
    sfx_cursor = 0

    def _peek_next_sfx_dur() -> float:
        if not sfx_active:
            return 0.0
        return sfx_entries[sfx_cursor % len(sfx_entries)][1]

    # Build rotating pool of fallback meme sub-videos (matching old shuffled multi-clip behavior)
    fallback_pool: list[str] = [p for p in options.fallback_sub_video_paths if p]
    if not fallback_pool and options.fallback_sub_video_path:
        fallback_pool = [options.fallback_sub_video_path]
    fallback_cursor = 0

    def _next_fallback_sub_video() -> str:
        nonlocal fallback_cursor
        if not fallback_pool:
            return ""
        chosen = fallback_pool[fallback_cursor % len(fallback_pool)]
        fallback_cursor += 1
        return chosen

    # Layer buckets -> flattened in strict Z-order at the end
    bg_items: list[TimelineItem] = []
    autofit_media_items: list[TimelineItem] = []
    card_items: list[TimelineItem] = []
    showcase_media_items: list[TimelineItem] = []
    audio_items: list[TimelineItem] = []

    cursor_t = 0.0

    def _emit_sfx(tag: str) -> float:
        nonlocal cursor_t, sfx_cursor
        if not sfx_active:
            return 0.0
        src_p, dur_s = sfx_entries[sfx_cursor % len(sfx_entries)]
        sfx_cursor += 1
        audio_items.append(
            TimelineItem(
                kind="audio",
                src=src_p,
                start_time=cursor_t,
                duration=dur_s,
                loop=False,
                volume=float(options.sfx_volume),
                tag=tag,
            )
        )
        cursor_t += dur_s
        return dur_s

    def _compile_node_tts_and_media(
        node: ThreadNode,
        *,
        card_x: int,
        card_y: int,
        card_w: int,
        sub_rect: tuple[int, int, int, int],
        media_rect: tuple[int, int, int, int],
        has_following_event: bool,
    ) -> list[TimelineItem]:
        """Emit card chunk(s), TTS audio(s), auto-fit image/fallback during TTS, and 75% showcase media after TTS.

        Returns the list of card TimelineItems created for this node (the last one stays extendable
        if this node has replies underneath).
        """
        nonlocal cursor_t
        chunks = _ensure_chunks(node)
        ordered = node.ordered_media()
        images = [m for m in ordered if m.kind == "image" and m.local_path]
        videos = [m for m in ordered if m.kind == "video" and m.local_path]
        audios = [m for m in ordered if m.kind == "audio" and m.local_path]
        tail_media: list[MediaAsset] = [*images[1:], *videos, *audios]

        tts_start = cursor_t
        created_cards: list[TimelineItem] = []

        # 1. Play TTS chunk by chunk (if split along sentences, previous chunk hides when next starts)
        for ch_idx, chunk in enumerate(chunks):
            ch_dur = max(0.3, float(chunk.audio_duration_sec or 0.0))
            _, ch_h = _display_card_size(chunk, card_w)
            is_last_chunk = ch_idx == len(chunks) - 1

            card_item = TimelineItem(
                kind="image",
                src=chunk.card_png_path,
                start_time=cursor_t,
                duration=ch_dur,  # Extended below for last chunk
                loop=False,
                volume=0.0,
                x=card_x,
                y=card_y,
                width=card_w,
                height=ch_h,
                fit="contain",
                tag=f"card:{chunk.chunk_id}",
            )
            card_items.append(card_item)
            created_cards.append(card_item)

            if chunk.audio_path:
                audio_items.append(
                    TimelineItem(
                        kind="audio",
                        src=chunk.audio_path,
                        start_time=cursor_t,
                        duration=ch_dur,
                        loop=False,
                        volume=1.0,
                        tag=f"tts:{chunk.chunk_id}",
                    )
                )
            cursor_t += ch_dur
            if not is_last_chunk:
                card_item.duration = cursor_t - card_item.start_time

        # Enforce minimum per-node display duration (e.g. 1.5s) at node level without stretching TTS audio
        min_node_dur = max(0.3, float(options.min_node_duration_sec or 0.0))
        if (cursor_t - tts_start) < min_node_dur:
            cursor_t = tts_start + min_node_dur
            if created_cards:
                created_cards[-1].duration = cursor_t - created_cards[-1].start_time

        tts_end = cursor_t
        tts_total_dur = max(0.0, tts_end - tts_start)

        # Hold auto-fit visual across trailing transition SFX so there is no black flash
        will_play_sfx_after_tts = sfx_active and (bool(tail_media) or has_following_event)
        autofit_dur = tts_total_dur + (_peek_next_sfx_dur() if will_play_sfx_after_tts else 0.0)

        sx, sy, sw, sh = sub_rect
        mx, my, mw, mh = media_rect
        sub_rad = max(0, int(options.layout.sub_radius_px or 0))
        if images:
            # First image holds from start of TTS until TTS finishes (+ transition SFX),
            # using the expanded available area below the card cluster so media is large and readable.
            autofit_media_items.append(
                TimelineItem(
                    kind="image",
                    src=images[0].local_path,
                    start_time=tts_start,
                    duration=autofit_dur,
                    loop=False,
                    volume=0.0,
                    x=mx,
                    y=my,
                    width=mw,
                    height=mh,
                    fit="contain",
                    radius_px=sub_rad,
                    tag=f"autofit:{node.node_id}:img_0",
                )
            )
        elif options.fallback_sub_video_enabled and fallback_pool:
            # Rotate through shuffled meme sub-videos (muted, loop=True) during TTS when no image exists
            fb_src = _next_fallback_sub_video()
            autofit_media_items.append(
                TimelineItem(
                    kind="video",
                    src=fb_src,
                    start_time=tts_start,
                    duration=autofit_dur,
                    loop=True,
                    volume=0.0,
                    x=sx,
                    y=sy,
                    width=sw,
                    height=sh,
                    fit=options.layout.sub_fit or "cover",
                    radius_px=sub_rad,
                    tag=f"fallback_sub:{node.node_id}",
                )
            )

        # 2. After TTS finishes -> play remaining media in order: images[1:] -> videos -> audios
        for m_idx, asset in enumerate(tail_media):
            _emit_sfx(f"sfx:{node.node_id}:before_media_{m_idx}")
            is_last_media = m_idx == len(tail_media) - 1
            hold_trailing_sfx = _peek_next_sfx_dur() if (sfx_active and (not is_last_media or has_following_event)) else 0.0

            if asset.kind == "image":
                slide_dur = float(options.image_slide_duration_sec)
                showcase_media_items.append(
                    TimelineItem(
                        kind="image",
                        src=asset.local_path,
                        start_time=cursor_t,
                        duration=slide_dur + hold_trailing_sfx,
                        loop=False,
                        volume=0.0,
                        x=show_x,
                        y=show_y,
                        width=show_w,
                        height=show_h,
                        fit="contain",
                        tag=f"showcase:{node.node_id}:img_{m_idx + 1}",
                    )
                )
                cursor_t += slide_dur
            elif asset.kind == "video":
                # Full native duration, no cap, with original video audio (volume=1.0)
                vid_dur = max(0.3, float(asset.duration_sec or 0.0))
                showcase_media_items.append(
                    TimelineItem(
                        kind="video",
                        src=asset.local_path,
                        start_time=cursor_t,
                        duration=vid_dur,
                        loop=False,
                        volume=1.0,
                        x=show_x,
                        y=show_y,
                        width=show_w,
                        height=show_h,
                        fit="contain",
                        tag=f"showcase:{node.node_id}:vid_{m_idx}",
                    )
                )
                cursor_t += vid_dur
            elif asset.kind == "audio":
                # Full native duration, no cap
                aud_dur = max(0.3, float(asset.duration_sec or 0.0))
                audio_items.append(
                    TimelineItem(
                        kind="audio",
                        src=asset.local_path,
                        start_time=cursor_t,
                        duration=aud_dur,
                        loop=False,
                        volume=1.0,
                        tag=f"media_audio:{node.node_id}:aud_{m_idx}",
                    )
                )
                cursor_t += aud_dur

        # Extend the final chunk's card through the end of this node's media
        if created_cards:
            created_cards[-1].duration = cursor_t - created_cards[-1].start_time

        return created_cards

    # --- Build list of enabled clusters: [Root] + [Comment_1, Comment_2, ...] ---
    enabled_comments = [c for c in thread.selected_comments() if c.enabled]
    clusters: list[tuple[ThreadNode, list[ThreadNode]]] = []
    if thread.root.enabled:
        clusters.append((thread.root, []))
    for cmt in enabled_comments:
        reps = [r for r in cmt.children if r.enabled]
        clusters.append((cmt, reps))

    for cl_idx, (parent_node, replies) in enumerate(clusters):
        has_next_cluster = cl_idx < len(clusters) - 1
        card_left, card_top, card_w, sub_rect, media_rect = _precompute_cluster_box(
            parent_node,
            replies,
            options.layout,
            canvas_w=canvas_w,
            canvas_h=canvas_h,
            max_card_zone_h=max_card_zone_h,
        )

        # Compile parent node (Post or Comment)
        parent_cards = _compile_node_tts_and_media(
            parent_node,
            card_x=card_left,
            card_y=card_top,
            card_w=card_w,
            sub_rect=sub_rect,
            media_rect=media_rect,
            has_following_event=bool(replies) or has_next_cluster,
        )
        active_stack: list[_ActiveCardSlot] = []
        if parent_cards:
            last_p = parent_cards[-1]
            active_stack.append(_ActiveCardSlot(item=last_p, bottom_y=int((last_p.y or card_top) + (last_p.height or 0))))

        # Compile replies sequentially underneath parent
        for r_idx, rep in enumerate(replies):
            _emit_sfx(f"sfx:{parent_node.node_id}:before_{rep.node_id}")
            has_following = (r_idx < len(replies) - 1) or has_next_cluster

            rep_chunks = _ensure_chunks(rep)
            rep_max_h = max(_display_card_size(ch, card_w)[1] for ch in rep_chunks)
            stack_bottom = active_stack[-1].bottom_y if active_stack else card_top
            proposed_y = stack_bottom + REPLY_STACK_GAP_PX if active_stack else card_top

            # Enforce 55% card zone cap: if adding this reply overflows 55%, hide previous replies
            # and expand this reply upward (overriding earlier replies/cards above)
            if proposed_y + rep_max_h > card_top + max_card_zone_h:
                # Close previous replies (keep parent if parent + rep fits; else hide parent too)
                parent_slot = active_stack[0] if active_stack else None
                for old_slot in active_stack[1:]:
                    old_slot.item.duration = max(0.1, cursor_t - old_slot.item.start_time)
                active_stack = active_stack[:1]

                if parent_slot is not None and (parent_slot.bottom_y + REPLY_STACK_GAP_PX + rep_max_h) <= (card_top + max_card_zone_h):
                    proposed_y = parent_slot.bottom_y + REPLY_STACK_GAP_PX
                else:
                    # Expand all the way up to card_top (overriding parent visually while reading this reply)
                    if parent_slot is not None:
                        parent_slot.item.duration = max(0.1, cursor_t - parent_slot.item.start_time)
                        active_stack = []
                    proposed_y = card_top

            rep_cards = _compile_node_tts_and_media(
                rep,
                card_x=card_left,
                card_y=proposed_y,
                card_w=card_w,
                sub_rect=sub_rect,
                media_rect=media_rect,
                has_following_event=has_following,
            )
            if rep_cards:
                last_r = rep_cards[-1]
                active_stack.append(
                    _ActiveCardSlot(item=last_r, bottom_y=int((last_r.y or proposed_y) + (last_r.height or 0)))
                )

        # Transition SFX after completing the entire cluster (before next comment)
        if has_next_cluster:
            _emit_sfx(f"sfx:after_{parent_node.node_id}")

        # All still-visible cards in this cluster stay on screen until the cluster finishes
        cluster_end = cursor_t
        for slot in active_stack:
            slot.item.duration = max(slot.item.duration, cluster_end - slot.item.start_time)

    total_duration = max(0.5, cursor_t)

    # Full-canvas looping background video (bottom-most visual layer)
    if options.bg_video_path:
        bg_items.append(
            TimelineItem(
                kind="video",
                src=options.bg_video_path,
                start_time=0.0,
                duration=total_duration,
                loop=True,
                volume=0.0,
                x=0,
                y=0,
                width=canvas_w,
                height=canvas_h,
                fit="cover",
                tag="background",
            )
        )

    # Background music (BGM) spanning entire timeline with loop=True
    if options.bgm_path and float(options.bgm_volume) > 0.0:
        audio_items.append(
            TimelineItem(
                kind="audio",
                src=options.bgm_path,
                start_time=0.0,
                duration=total_duration,
                loop=True,
                volume=float(options.bgm_volume),
                tag="bgm",
            )
        )

    # Flatten all layers into a single standalone array (array order = z-layer order!)
    flat_items: list[TimelineItem] = [
        *bg_items,
        *autofit_media_items,
        *card_items,
        *showcase_media_items,
        *audio_items,
    ]

    return TimelineScript(
        version=2,
        canvas_width=canvas_w,
        canvas_height=canvas_h,
        fps=int(options.fps),
        total_duration=total_duration,
        items=flat_items,
    )


def validate_timeline_script(
    script: TimelineScript,
    *,
    check_files_exist: bool = True,
) -> None:
    """Fail-fast pre-render validation gate for `timeline_script.json`.

    Raises ValueError with an actionable message if any item has invalid timing,
    out-of-bounds visual geometry, or a missing/empty source asset.
    """
    if script.total_duration <= 0.0:
        raise ValueError("TimelineScript có total_duration <= 0.")
    if not script.items:
        raise ValueError("TimelineScript không có item nào để render.")

    cw = int(script.canvas_width)
    ch = int(script.canvas_height)
    if cw < 64 or ch < 64:
        raise ValueError(f"Kích thước canvas không hợp lệ: {cw}x{ch}.")

    for idx, item in enumerate(script.items):
        label = item.tag or f"item[{idx}]"
        if item.start_time < -1e-6:
            raise ValueError(f"[{label}] start_time âm ({item.start_time}).")
        if item.duration <= 0.0:
            raise ValueError(f"[{label}] duration phải > 0 ({item.duration}).")
        if not item.src:
            raise ValueError(f"[{label}] thiếu đường dẫn src.")
        if check_files_exist:
            p = Path(item.src)
            if not p.is_file() or p.stat().st_size <= 0:
                raise ValueError(f"[{label}] file tài nguyên không tồn tại hoặc rỗng: {item.src}")

        if item.kind in ("image", "video"):
            x = int(item.x or 0)
            y = int(item.y or 0)
            w = int(item.width or 0)
            h = int(item.height or 0)
            if w <= 0 or h <= 0:
                raise ValueError(f"[{label}] kích thước visual không hợp lệ: {w}x{h}.")
            if x < 0 or y < 0 or x + w > cw + 2 or y + h > ch + 2:
                raise ValueError(
                    f"[{label}] tọa độ ({x},{y},{w}x{h}) vượt khung canvas {cw}x{ch}."
                )
        elif item.kind == "audio":
            if item.volume <= 0.0:
                raise ValueError(f"[{label}] audio item có volume <= 0 (nên bị loại khỏi kịch bản).")
