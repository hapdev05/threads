"""High-CTR Metadata Generator (Title, Description, Hashtags) for Shorts/TikTok/Reels."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import logging
from pathlib import Path
import re
from typing import Any

from ..core.config import AppSettings
from ..core.models import SegmentItem, ensure_root_first
from .gemini_client import GeminiClientError, generate_gemini_json, resolve_gemini_credentials

logger = logging.getLogger("threadstudio.ai")

MAX_TITLE_LEN = 95
DEFAULT_BASE_TAGS = ["shorts", "threads"]


@dataclass
class GeneratedMetadata:
    title: str
    description: str
    keywords: list[str] = field(default_factory=list)
    used_ai: bool = False
    model: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "description": self.description,
            "keywords": list(self.keywords),
            "used_ai": self.used_ai,
            "model": self.model,
        }


def _clean_hashtag_token(raw: str) -> str:
    token = str(raw or "").strip().lstrip("#").strip()
    if not token:
        return ""
    # Replace internal spaces with underscores and drop stray punctuation
    token = re.sub(r"\s+", "_", token)
    token = re.sub(r"[^\wà-ỹÀ-ỸđĐ_]", "", token)
    return token[:40]


def normalize_keywords_list(raw_keywords: Any, *, fallback: list[str] | None = None) -> list[str]:
    items: list[str] = []
    if isinstance(raw_keywords, str):
        parts = re.split(r"[,，\n#]+", raw_keywords)
    elif isinstance(raw_keywords, list):
        parts = []
        for elem in raw_keywords:
            parts.extend(re.split(r"[,，\n]+", str(elem)))
    else:
        parts = []

    seen_lower: set[str] = set()
    for p in parts:
        cleaned = _clean_hashtag_token(p)
        if cleaned and cleaned.lower() not in seen_lower:
            seen_lower.add(cleaned.lower())
            items.append(cleaned)

    for base in (fallback or DEFAULT_BASE_TAGS):
        b_clean = _clean_hashtag_token(base)
        if b_clean and b_clean.lower() not in seen_lower:
            seen_lower.add(b_clean.lower())
            items.append(b_clean)

    return items[:10]


def _clamp_title(raw_title: str, max_len: int = 100) -> str:
    # Remove trailing hashtags if LLM accidentally appended them inside title
    cleaned = re.sub(r"(?:\s+#\S+)+\s*$", "", (raw_title or "").strip()).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if len(cleaned) <= max_len:
        return cleaned
    cut = cleaned[: max_len - 1].rsplit(" ", 1)[0].strip()
    return (cut or cleaned[: max_len - 1]) + "…"


def build_heuristic_metadata(
    segments: list[SegmentItem] | None = None,
    *,
    fallback_title: str = "",
    fallback_description: str = "",
    fallback_keywords: list[str] | None = None,
    video_filename: str = "",
) -> GeneratedMetadata:
    """Clean deterministic fallback metadata when AI is disabled or unreachable."""
    ordered = ensure_root_first(list(segments or []))
    enabled = [s for s in ordered if s.enabled and (s.spoken_text.strip() or s.raw_text.strip())]
    root_seg = next((s for s in enabled if s.is_root_post), enabled[0] if enabled else None)

    if root_seg is not None:
        root_text = (root_seg.raw_text or root_seg.spoken_text).strip()
        first_sentence = re.split(r"(?<=[.!?])\s+|\n+", root_text)[0].strip()
        title = _clamp_title(first_sentence or root_text, max_len=MAX_TITLE_LEN)
        desc_lines = [root_text]
        if len(enabled) > 1:
            desc_lines.append("\nBạn nghĩ sao về những bình luận trong bài này? Để lại ý kiến bên dưới nhé!")
        description = "\n".join(desc_lines).strip()
    else:
        stem = Path(video_filename).stem if video_filename else "Video Shorts"
        title = _clamp_title(fallback_title.strip() or stem, max_len=MAX_TITLE_LEN)
        description = fallback_description.strip()

    keywords = normalize_keywords_list(fallback_keywords or ["shorts", "threads", "xuhuong"])
    return GeneratedMetadata(
        title=title or "Threads Shorts",
        description=description,
        keywords=keywords,
        used_ai=False,
        model="",
    )


def load_segments_for_output_video(job_dir: Path) -> list[SegmentItem]:
    """Load saved script segments from an output video's job folder (root post guaranteed first)."""
    for fname in ("content-reviewed.json", "timeline.json", "content.json"):
        fpath = job_dir / fname
        if not fpath.is_file():
            continue
        try:
            raw = json.loads(fpath.read_text(encoding="utf-8"))
            if isinstance(raw, list) and raw:
                segs = [SegmentItem.from_dict(item) for item in raw if isinstance(item, dict)]
                if segs:
                    return ensure_root_first(segs)
        except Exception:
            continue
    return []


def generate_high_ctr_metadata(
    *,
    segments: list[SegmentItem] | None = None,
    fallback_title: str = "",
    fallback_description: str = "",
    fallback_keywords: list[str] | None = None,
    video_filename: str = "",
    custom_prompt: str = "",
    target_platforms: list[str] | None = None,
    settings: AppSettings | None = None,
    api_key: str = "",
    model: str = "",
    require_ai: bool = False,
) -> GeneratedMetadata:
    """Generate High-CTR Title, Description & Hashtags via Gemini from script or fallback context."""
    heuristic = build_heuristic_metadata(
        segments,
        fallback_title=fallback_title,
        fallback_description=fallback_description,
        fallback_keywords=fallback_keywords,
        video_filename=video_filename,
    )

    ordered = ensure_root_first(list(segments or []))
    enabled = [s for s in ordered if s.enabled and (s.spoken_text.strip() or s.raw_text.strip())]

    script_blocks: list[dict[str, Any]] = []
    for idx, seg in enumerate(enabled[:12]):
        script_blocks.append(
            {
                "role": "POST_GOC" if seg.is_root_post or idx == 0 else f"COMMENT_{idx}",
                "author": seg.username,
                "likes": seg.likes,
                "content": (seg.spoken_text or seg.raw_text).strip(),
            }
        )

    has_script = bool(script_blocks)
    has_draft = bool(fallback_title.strip() or fallback_description.strip() or custom_prompt.strip())
    if not has_script and not has_draft and not video_filename:
        if require_ai:
            raise ValueError("Chưa có kịch bản video hoặc thông tin nháp để tạo Metadata.")
        return heuristic

    platforms_str = ", ".join(target_platforms or ["YouTube Shorts", "TikTok"])
    user_directive = custom_prompt.strip()

    prompt_lines = [
        f"Bạn là chuyên gia tối ưu nội dung Viral Short-form Video ({platforms_str}) tại thị trường Việt Nam.",
        "Nhiệm vụ: Đọc kỹ nội dung kịch bản video (gồm Bài Post gốc và các Bình luận nổi bật) hoặc thông tin ngữ cảnh bên dưới, "
        "sau đó tạo bộ Metadata có tỷ lệ bấm xem (High CTR) và tỷ lệ giữ chân cao nhất.",
        "",
        "NGUYÊN TẮC HIGH CTR BẮT BUỘC:",
        "1. `title` (Tiêu đề):",
        "   - Đánh thẳng vào sự tò mò (Curiosity Gap), cảm xúc đồng cảm, bất ngờ hoặc tranh luận thú vị từ Bài gốc & Top bình luận.",
        "   - KHÔNG tóm tắt nhạt nhẽo kiểu sách giáo khoa, KHÔNG tiết lộ hết câu kết làm mất lý do xem hết video, KHÔNG bịa sai sự thật ngoài kịch bản.",
        f"   - Ngắn gọn, súc tích, TUYỆT ĐỐI không quá {MAX_TITLE_LEN} ký tự, KHÔNG chèn hashtag (#...) vào tiêu đề.",
        "2. `description` (Mô tả / Caption):",
        "   - Viết 2–3 câu tự nhiên dẫn dắt câu chuyện và KẾT THÚC bằng 1 câu hỏi mở kích thích người xem để lại bình luận tranh luận.",
        "   - KHÔNG gắn danh sách hashtag ở cuối mô tả (vì hashtag đã tách riêng vào mảng `keywords`).",
        "3. `keywords` (Hashtags / Từ khóa):",
        "   - Mảng từ 5 đến 8 từ khóa viết liền hoặc nối gạch dưới, KHÔNG có dấu `#` ở đầu.",
        "   - Kết hợp 2–3 thẻ xu hướng (`shorts`, `threads`, `xuhuong`) + 3–5 thẻ ngách bám sát chủ đề thực tế của bài viết.",
    ]

    if user_directive:
        prompt_lines.extend(
            [
                "",
                "YÊU CẦU ĐỊNH HƯỚNG RIÊNG TỪ NGƯỜI DÙNG (ƯU TIÊN TUÂN THỦ PHONG CÁCH/GÓC NHÌN NÀY):",
                user_directive,
            ]
        )

    prompt_lines.extend(
        [
            "",
            "Trả về DUY NHẤT một JSON object hợp lệ theo đúng cấu trúc:",
            '{"title": "...", "description": "...", "keywords": ["shorts", "threads", "..."]}',
        ]
    )

    context_payload: dict[str, Any] = {}
    if script_blocks:
        context_payload["script_segments"] = script_blocks
    if fallback_title.strip():
        context_payload["current_title_draft"] = fallback_title.strip()
    if fallback_description.strip():
        context_payload["current_description_draft"] = fallback_description.strip()
    if fallback_keywords:
        context_payload["current_keywords"] = list(fallback_keywords)
    if video_filename:
        context_payload["video_filename"] = video_filename

    full_prompt = "\n".join(prompt_lines) + "\n\nNGỮ CẢNH VIDEO:\n" + json.dumps(context_payload, ensure_ascii=False, indent=2)

    try:
        _, resolved_model = resolve_gemini_credentials(settings, api_key=api_key, model=model)
        parsed = generate_gemini_json(
            [{"text": full_prompt}],
            settings=settings,
            api_key=api_key,
            model=model,
            temperature=0.65 if user_directive else 0.55,
        )
        if not isinstance(parsed, dict):
            raise GeminiClientError("Phản hồi từ Gemini không đúng cấu trúc JSON object.")

        ai_title = _clamp_title(str(parsed.get("title") or "").strip(), max_len=100)
        ai_desc = str(parsed.get("description") or "").strip()
        ai_keywords = normalize_keywords_list(parsed.get("keywords"), fallback=DEFAULT_BASE_TAGS)

        if not ai_title:
            raise GeminiClientError("Gemini không sinh được tiêu đề hợp lệ.")

        return GeneratedMetadata(
            title=ai_title,
            description=ai_desc or heuristic.description,
            keywords=ai_keywords or heuristic.keywords,
            used_ai=True,
            model=resolved_model,
        )
    except Exception as exc:
        if require_ai:
            if isinstance(exc, GeminiClientError):
                raise
            raise GeminiClientError(f"Lỗi khi tạo Metadata bằng Gemini: {exc}") from exc
        logger.warning("Không thể tạo Metadata High CTR bằng AI (%s) — dùng bản tiêu chuẩn thay thế.", exc)
        return heuristic
