"""Domain models for batch jobs, scraped Threads content, layout geometry, and presets."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any
import uuid


class CommentMode(str, Enum):
    AUTHOR_ONLY = "author_only"
    TOP_LIKES_NO_AUTHOR = "top_likes_no_author"
    TOP_LIKES_WITH_AUTHOR = "top_likes_with_author"


class VoiceAssignMode(str, Enum):
    RANDOM = "random"
    ROUND_ROBIN = "round_robin"
    SINGLE = "single"


class JobStage(str, Enum):
    QUEUED = "queued"
    SCRAPING = "scraping"
    NORMALIZING = "normalizing"
    AWAITING_REVIEW = "awaiting_review"
    GENERATING_METADATA = "generating_metadata"
    SYNTHESIZING = "synthesizing"
    RENDERING = "rendering"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


STAGE_LABELS_VI: dict[str, str] = {
    JobStage.QUEUED.value: "Chờ xử lý",
    JobStage.SCRAPING.value: "Đang cào Threads",
    JobStage.NORMALIZING.value: "Xử lý từ viết tắt",
    JobStage.AWAITING_REVIEW.value: "Chờ duyệt kịch bản",
    JobStage.GENERATING_METADATA.value: "Tạo Metadata High CTR",
    JobStage.SYNTHESIZING.value: "Đang tạo giọng & thẻ",
    JobStage.RENDERING.value: "Đang ghép MP4",
    JobStage.PAUSED.value: "Đã tạm dừng",
    JobStage.COMPLETED.value: "Hoàn tất",
    JobStage.FAILED.value: "Lỗi",
    JobStage.CANCELLED.value: "Đã hủy",
}


STAGE_SAFE_X_PCT: float = 1.5
STAGE_SAFE_TOP_PCT: float = 2.0
STAGE_SAFE_BOTTOM_PCT: float = 2.0
STAGE_SNAP_GAP_PCT: float = 1.25
STAGE_BASE_CARD_W_RATIO: float = 880.0 / 1080.0


@dataclass
class LayoutConfig:
    """Normalized percentage coordinates on a 1080x1920 (9:16) canvas."""

    # Comment / Post Card
    card_x_pct: float = 50.0
    card_y_pct: float = 28.0
    card_scale_pct: float = 108.0
    card_radius_px: int = 0
    card_theme: str = "light"  # "light" | "dark"
    hide_username: bool = False

    # Secondary B-Roll / Meme Video
    sub_enabled: bool = True
    sub_auto_adjust: bool = True
    sub_x_pct: float = 50.0
    sub_y_pct: float = 64.0
    sub_w_pct: float = 86.0
    sub_h_pct: float = 26.0
    sub_radius_px: int = 0
    sub_fit: str = "cover"  # "cover" | "contain"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LayoutConfig:
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


@dataclass(frozen=True)
class StageSolvedPct:
    """Resolved percentage bounding boxes on a 9:16 stage after clamping and collision-push."""

    card_left_pct: float
    card_top_pct: float
    card_w_pct: float
    card_h_pct: float
    sub_left_pct: float
    sub_top_pct: float
    sub_w_pct: float
    sub_h_pct: float
    sub_pushed: bool


@dataclass(frozen=True)
class StageSolvedPx:
    """Resolved pixel bounding boxes on a 1080x1920 (or custom 9:16) canvas."""

    card_left: int
    card_top: int
    card_w: int
    card_h: int
    sub_left: int
    sub_top: int
    sub_w: int
    sub_h: int
    sub_pushed: bool


def _clamp_float(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def solve_stage_layout_pct(
    layout: LayoutConfig,
    *,
    card_h_pct: float | None = None,
    card_aspect_h_over_w: float | None = None,
) -> StageSolvedPct:
    """Solve 9:16 stage positions with card screen-bounds clamping & Mode-1 secondary collision push."""
    max_w_pct = 100.0 - 2.0 * STAGE_SAFE_X_PCT
    max_h_pct = 100.0 - STAGE_SAFE_TOP_PCT - STAGE_SAFE_BOTTOM_PCT

    raw_card_w_pct = _clamp_float(
        STAGE_BASE_CARD_W_RATIO * float(layout.card_scale_pct),
        22.2222,
        max_w_pct,
    )
    if card_h_pct is not None:
        raw_card_h_pct = max(4.0, float(card_h_pct))
    else:
        aspect = max(0.05, float(card_aspect_h_over_w if card_aspect_h_over_w is not None else 0.32))
        raw_card_h_pct = raw_card_w_pct * (9.0 / 16.0) * aspect

    if raw_card_h_pct > max_h_pct:
        fit_ratio = max_h_pct / raw_card_h_pct
        final_card_w_pct = max(15.0, raw_card_w_pct * fit_ratio)
        final_card_h_pct = max_h_pct
    else:
        final_card_w_pct = raw_card_w_pct
        final_card_h_pct = raw_card_h_pct

    # Priority 1: Card stays inside screen bounds; hitting top pushes bottom downward
    card_left_pct = _clamp_float(
        float(layout.card_x_pct) - final_card_w_pct / 2.0,
        STAGE_SAFE_X_PCT,
        100.0 - STAGE_SAFE_X_PCT - final_card_w_pct,
    )
    card_top_pct = _clamp_float(
        float(layout.card_y_pct) - final_card_h_pct / 2.0,
        STAGE_SAFE_TOP_PCT,
        100.0 - STAGE_SAFE_BOTTOM_PCT - final_card_h_pct,
    )
    card_bottom_pct = card_top_pct + final_card_h_pct

    # Priority 2: Secondary video stays at user Y% unless collided from above (Mode 1)
    sub_w_pct = _clamp_float(float(layout.sub_w_pct), 10.0, max_w_pct)
    sub_h_pct = _clamp_float(float(layout.sub_h_pct), 8.0, max_h_pct)
    sub_left_pct = _clamp_float(
        float(layout.sub_x_pct) - sub_w_pct / 2.0,
        STAGE_SAFE_X_PCT,
        100.0 - STAGE_SAFE_X_PCT - sub_w_pct,
    )
    desired_sub_top_pct = _clamp_float(
        float(layout.sub_y_pct) - sub_h_pct / 2.0,
        STAGE_SAFE_TOP_PCT,
        100.0 - STAGE_SAFE_BOTTOM_PCT - sub_h_pct,
    )

    horiz_overlap = (card_left_pct < sub_left_pct + sub_w_pct) and (
        card_left_pct + final_card_w_pct > sub_left_pct
    )
    vert_collision = (card_top_pct <= desired_sub_top_pct + sub_h_pct) and (
        card_bottom_pct + STAGE_SNAP_GAP_PCT > desired_sub_top_pct
    )

    if layout.sub_enabled and layout.sub_auto_adjust and horiz_overlap and vert_collision:
        pushed_top_pct = card_bottom_pct + STAGE_SNAP_GAP_PCT
        max_sub_top_pct = max(STAGE_SAFE_TOP_PCT, 100.0 - STAGE_SAFE_BOTTOM_PCT - sub_h_pct)
        sub_top_pct = min(pushed_top_pct, max_sub_top_pct)
        sub_pushed = sub_top_pct > desired_sub_top_pct + 0.05
    else:
        sub_top_pct = desired_sub_top_pct
        sub_pushed = False

    return StageSolvedPct(
        card_left_pct=card_left_pct,
        card_top_pct=card_top_pct,
        card_w_pct=final_card_w_pct,
        card_h_pct=final_card_h_pct,
        sub_left_pct=sub_left_pct,
        sub_top_pct=sub_top_pct,
        sub_w_pct=sub_w_pct,
        sub_h_pct=sub_h_pct,
        sub_pushed=sub_pushed,
    )


def solve_stage_layout_px(
    layout: LayoutConfig,
    orig_card_w: int,
    orig_card_h: int,
    *,
    canvas_w: int = 1080,
    canvas_h: int = 1920,
) -> StageSolvedPx:
    """Convert solved percentage layout into even-sized pixel coordinates for FFmpeg yuv420p."""
    aspect = float(max(1, orig_card_h)) / float(max(1, orig_card_w))
    pct = solve_stage_layout_pct(layout, card_aspect_h_over_w=aspect)

    card_w = max(64, int(round(canvas_w * pct.card_w_pct / 100.0)) & ~1)
    card_h = max(32, int(round(canvas_h * pct.card_h_pct / 100.0)) & ~1)
    sub_w = max(64, int(round(canvas_w * pct.sub_w_pct / 100.0)) & ~1)
    sub_h = max(64, int(round(canvas_h * pct.sub_h_pct / 100.0)) & ~1)

    card_left = max(0, min(canvas_w - card_w, int(round(canvas_w * pct.card_left_pct / 100.0))))
    card_top = max(0, min(canvas_h - card_h, int(round(canvas_h * pct.card_top_pct / 100.0))))
    sub_left = max(0, min(canvas_w - sub_w, int(round(canvas_w * pct.sub_left_pct / 100.0))))
    sub_top = max(0, min(canvas_h - sub_h, int(round(canvas_h * pct.sub_top_pct / 100.0))))

    return StageSolvedPx(
        card_left=card_left,
        card_top=card_top,
        card_w=card_w,
        card_h=card_h,
        sub_left=sub_left,
        sub_top=sub_top,
        sub_w=sub_w,
        sub_h=sub_h,
        sub_pushed=pct.sub_pushed,
    )


@dataclass
class MediaConfig:
    """Folder paths and audio mixing levels."""

    bg_video_dir: str = ""
    sub_video_dir: str = ""
    bgm_dir: str = ""
    sfx_dir: str = ""
    bgm_enabled: bool = True
    bgm_volume_pct: int = 20
    sfx_enabled: bool = False
    sfx_volume_pct: int = 40

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MediaConfig:
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


@dataclass
class PresetProfile:
    """One-click workflow preset (e.g., Storytelling vs. Meme Comments)."""

    name: str
    comment_mode: str = CommentMode.TOP_LIKES_WITH_AUTHOR.value
    max_comments: int = 6
    voice_speed: float = 1.20
    voice_assign_mode: str = VoiceAssignMode.RANDOM.value
    selected_voices: list[str] = field(default_factory=list)
    media: MediaConfig = field(default_factory=MediaConfig)
    layout: LayoutConfig = field(default_factory=LayoutConfig)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "comment_mode": self.comment_mode,
            "max_comments": self.max_comments,
            "voice_speed": self.voice_speed,
            "voice_assign_mode": self.voice_assign_mode,
            "selected_voices": list(self.selected_voices),
            "media": self.media.to_dict(),
            "layout": self.layout.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PresetProfile:
        return cls(
            name=data.get("name", "Mặc định"),
            comment_mode=data.get("comment_mode", CommentMode.TOP_LIKES_WITH_AUTHOR.value),
            max_comments=int(data.get("max_comments", 6)),
            voice_speed=float(data.get("voice_speed", 1.20)),
            voice_assign_mode=data.get("voice_assign_mode", VoiceAssignMode.RANDOM.value),
            selected_voices=list(data.get("selected_voices", [])),
            media=MediaConfig.from_dict(data.get("media", {})),
            layout=LayoutConfig.from_dict(data.get("layout", {})),
        )


@dataclass
class SegmentItem:
    """One spoken & rendered card segment (index 0 = root post, 1..N = comments)."""

    seg_id: str
    is_root_post: bool
    username: str
    avatar_url: str = ""
    avatar_local: str = ""
    raw_text: str = ""
    spoken_text: str = ""
    image_urls: list[str] = field(default_factory=list)
    image_locals: list[str] = field(default_factory=list)
    likes: int = 0
    replies: int = 0
    reposts: int = 0
    enabled: bool = True
    voice_id: str = ""
    card_png_path: str = ""
    audio_wav_path: str = ""
    duration_sec: float = 0.0
    start_sec: float = 0.0
    end_sec: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SegmentItem:
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


def ensure_root_first(segments: list[SegmentItem]) -> list[SegmentItem]:
    """Guarantee root post segment(s) always appear at index 0 before any comment segments."""
    if not segments:
        return []
    roots = [s for s in segments if s.is_root_post]
    comments = [s for s in segments if not s.is_root_post]
    if not roots:
        segments[0].is_root_post = True
        return list(segments)
    return [*roots, *comments]


@dataclass
class VideoJob:
    """Tracks one Threads-to-MP4 job across all pipeline stages."""

    job_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    source_url: str = ""
    manual_script: str = ""
    title_slug: str = "threads-video"
    created_at: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

    # Per-job snapshot of settings so batch jobs stay isolated
    require_review: bool = True
    use_offline_normalizer: bool = True
    use_ai_normalizer: bool = True
    generate_high_ctr_metadata: bool = True
    comment_mode: str = CommentMode.TOP_LIKES_WITH_AUTHOR.value
    max_comments: int = 6
    voice_speed: float = 1.20
    voice_assign_mode: str = VoiceAssignMode.RANDOM.value
    selected_voices: list[str] = field(default_factory=list)
    layout: LayoutConfig = field(default_factory=LayoutConfig)
    media: MediaConfig = field(default_factory=MediaConfig)

    # Runtime state & generated metadata
    stage: str = JobStage.QUEUED.value
    progress_pct: float = 0.0
    status_detail: str = "Đang nằm trong hàng đợi"
    error_message: str = ""
    output_dir: str = ""
    output_mp4: str = ""
    total_duration_sec: float = 0.0
    segments: list[SegmentItem] = field(default_factory=list)
    generated_title: str = ""
    generated_description: str = ""
    generated_keywords: list[str] = field(default_factory=list)
    steps: list[dict[str, Any]] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)

    def init_pipeline_steps(self) -> None:
        """Build ordered step tracker matching this job's enabled options."""
        built: list[dict[str, Any]] = [
            {
                "key": "scrape",
                "label": "Cào bài & bình luận Threads",
                "status": "pending",
                "detail": "",
            },
            {
                "key": "offline_norm",
                "label": "Sửa từ viết tắt (Từ điển offline)",
                "status": "pending" if self.use_offline_normalizer else "skipped",
                "detail": "" if self.use_offline_normalizer else "Đã tắt",
            },
            {
                "key": "ai_norm",
                "label": "Sửa từ viết tắt bằng AI (Gemini)",
                "status": "pending" if self.use_ai_normalizer else "skipped",
                "detail": "" if self.use_ai_normalizer else "Đã tắt",
            },
        ]
        if self.require_review:
            built.append(
                {
                    "key": "review",
                    "label": "Duyệt kịch bản",
                    "status": "pending",
                    "detail": "",
                }
            )
        built.extend(
            [
                {
                    "key": "metadata",
                    "label": "Tạo Metadata High CTR",
                    "status": "pending" if self.generate_high_ctr_metadata else "skipped",
                    "detail": "" if self.generate_high_ctr_metadata else "Đã tắt",
                },
                {
                    "key": "tts",
                    "label": "Tạo giọng đọc AI & Thẻ",
                    "status": "pending",
                    "detail": "",
                },
                {
                    "key": "render",
                    "label": "Ghép video MP4 (1080x1920)",
                    "status": "pending",
                    "detail": "",
                },
            ]
        )
        self.steps = built

    def update_step(self, key: str, status: str, detail: str | None = None) -> None:
        if not self.steps:
            self.init_pipeline_steps()
        for step in self.steps:
            if step["key"] == key:
                step["status"] = status
                if detail is not None:
                    step["detail"] = detail
                return

    def append_log(self, message: str) -> str:
        stamp = datetime.now().strftime("%H:%M:%S")
        line = f"[{stamp}] {message}"
        self.logs.append(line)
        if len(self.logs) > 200:
            self.logs = self.logs[-200:]
        return line

    def ensure_root_first(self) -> list[SegmentItem]:
        self.segments = ensure_root_first(self.segments)
        return self.segments

    def ensure_output_dir(self, base_output: Path) -> Path:
        if self.output_dir:
            out = Path(self.output_dir)
        else:
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            out = base_output / f"threads-{stamp}-{self.job_id}"
            self.output_dir = str(out)
        for sub in ("audio", "cards", "styled-cards", "clips", "video-phu", "media-cache"):
            (out / sub).mkdir(parents=True, exist_ok=True)
        return out

    @property
    def enabled_segments(self) -> list[SegmentItem]:
        ordered = ensure_root_first(self.segments)
        return [s for s in ordered if s.enabled and (s.spoken_text.strip() or s.raw_text.strip())]

    def to_storage_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "source_url": self.source_url,
            "manual_script": self.manual_script,
            "title_slug": self.title_slug,
            "created_at": self.created_at,
            "require_review": self.require_review,
            "use_offline_normalizer": self.use_offline_normalizer,
            "use_ai_normalizer": self.use_ai_normalizer,
            "generate_high_ctr_metadata": self.generate_high_ctr_metadata,
            "comment_mode": self.comment_mode,
            "max_comments": self.max_comments,
            "voice_speed": self.voice_speed,
            "voice_assign_mode": self.voice_assign_mode,
            "selected_voices": list(self.selected_voices),
            "layout": self.layout.to_dict(),
            "media": self.media.to_dict(),
            "stage": self.stage,
            "progress_pct": self.progress_pct,
            "status_detail": self.status_detail,
            "error_message": self.error_message,
            "output_dir": self.output_dir,
            "output_mp4": self.output_mp4,
            "total_duration_sec": self.total_duration_sec,
            "segments": [s.to_dict() for s in ensure_root_first(self.segments)],
            "generated_title": self.generated_title,
            "generated_description": self.generated_description,
            "generated_keywords": list(self.generated_keywords),
            "steps": [dict(st) for st in self.steps],
            "logs": list(self.logs[-120:]),
        }

    @classmethod
    def from_storage_dict(cls, raw: dict[str, Any]) -> VideoJob:
        raw_segs = raw.get("segments") or []
        segs = ensure_root_first([SegmentItem.from_dict(s) for s in raw_segs if isinstance(s, dict)])
        job = cls(
            job_id=str(raw.get("job_id") or uuid.uuid4().hex[:8]),
            source_url=str(raw.get("source_url") or ""),
            manual_script=str(raw.get("manual_script") or ""),
            title_slug=str(raw.get("title_slug") or "threads-video"),
            created_at=str(raw.get("created_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            require_review=bool(raw.get("require_review", False)),
            use_offline_normalizer=bool(raw.get("use_offline_normalizer", True)),
            use_ai_normalizer=bool(raw.get("use_ai_normalizer", True)),
            generate_high_ctr_metadata=bool(raw.get("generate_high_ctr_metadata", True)),
            comment_mode=str(raw.get("comment_mode") or CommentMode.TOP_LIKES_WITH_AUTHOR.value),
            max_comments=int(raw.get("max_comments") or 6),
            voice_speed=float(raw.get("voice_speed") or 1.25),
            voice_assign_mode=str(raw.get("voice_assign_mode") or VoiceAssignMode.RANDOM.value),
            selected_voices=[str(v) for v in (raw.get("selected_voices") or [])],
            layout=LayoutConfig.from_dict(raw.get("layout") if isinstance(raw.get("layout"), dict) else {}),
            media=MediaConfig.from_dict(raw.get("media") if isinstance(raw.get("media"), dict) else {}),
            stage=str(raw.get("stage") or JobStage.PAUSED.value),
            progress_pct=float(raw.get("progress_pct") or 0.0),
            status_detail=str(raw.get("status_detail") or ""),
            error_message=str(raw.get("error_message") or ""),
            output_dir=str(raw.get("output_dir") or ""),
            output_mp4=str(raw.get("output_mp4") or ""),
            total_duration_sec=float(raw.get("total_duration_sec") or 0.0),
            segments=segs,
            generated_title=str(raw.get("generated_title") or ""),
            generated_description=str(raw.get("generated_description") or ""),
            generated_keywords=[str(k) for k in (raw.get("generated_keywords") or [])],
            steps=[dict(st) for st in (raw.get("steps") or []) if isinstance(st, dict)],
            logs=[str(x) for x in (raw.get("logs") or [])],
        )
        if not job.steps:
            job.init_pipeline_steps()
        return job

