"""AI & deterministic Vietnamese teencode normalizer + Gemini Vision OCR."""
from __future__ import annotations

import base64
import json
import logging
from pathlib import Path
import re
from typing import Callable

from ..core.config import AppSettings
from ..core.models import SegmentItem
from .gemini_client import generate_gemini_json, has_gemini_api_key

logger = logging.getLogger("threadstudio.ai")

# Gemini AI normalization prompt constants (easy to customize)
EMOTION_RULE_WITH_CUES = (
    "Nếu câu có tiếng cười lớn (=))), haha) có thể chèn [cười], thở dài chèn [thở dài]."
)
EMOTION_RULE_NO_CUES = (
    "Bỏ toàn bộ ký hiệu mặt cười (:))), =))), emoji) để máy đọc TTS tự nhiên nhất."
)

GEMINI_NORMALIZE_PROMPT_TEMPLATE = """\
Bạn là biên tập viên video chuyên nghiệp, chuyên chuẩn bị lời thoại TTS tiếng Việt cho video đọc bình luận trên Threads.
Bạn sẽ nhận được một danh sách các bài viết/bình luận (comment) từ Threads (có thể kèm theo ảnh đính kèm).

Nhiệm vụ:
1. Sửa và bung toàn bộ từ viết tắt, teencode sang tiếng Việt chuẩn, tự nhiên để đọc thành tiếng (ví dụ: ko->không, đc->được, nc->nước, nnay->như này, pic cờ bôn->pickleball...).
2. Giữ nguyên giọng điệu đời thường, tự nhiên của người viết; KHÔNG tóm tắt, KHÔNG bịa thêm ý.
3. Xử lý ảnh đính kèm (nếu đoạn có ảnh):
   - Phân tích nội dung ảnh đính kèm của đoạn đó.
   - Nếu ảnh chỉ là meme, không chứa thông tin hoặc ảnh biểu cảm, minh họa cảm xúc của nhân vật: KHÔNG thêm bất kỳ nội dung nào từ ảnh.
   - Nếu ảnh chứa thông tin quan trọng liên quan đến nội dung văn bản (như đoạn chat, tin nhắn, chữ, số liệu, thông báo...): hãy bổ sung trực tiếp phần nội dung quan trọng đó vào lời thoại sao cho mạch lạc.
   - TUYỆT ĐỐI KHÔNG dùng các cụm từ dẫn giải như "nội dung của ảnh là...", "trong ảnh có...", "ảnh chụp cho thấy..."; chỉ viết thẳng nội dung đó vào lời thoại.
4. {emotion_rule}

Trả về DUY NHẤT một JSON object dạng {{"<seg_id>": "<lời đọc chuẩn>"}}."""

# High-frequency Vietnamese Threads/TikTok slang & abbreviations
_VI_TEENCODE_MAP: dict[str, str] = {
    "ko": "không",
    "k": "không",
    "kh": "không",
    "khum": "không",
    "hong": "không",
    "hông": "không",
    "hok": "không",
    "đc": "được",
    "dc": "được",
    "dk": "được",
    "đk": "được",
    "nc": "nước",
    "nnay": "như này",
    "ntn": "như thế nào",
    "trc": "trước",
    "bh": "bây giờ",
    "h": "giờ",
    "mn": "mọi người",
    "mng": "mọi người",
    "mik": "mình",
    "mk": "mình",
    "mh": "mình",
    "tui": "tôi",
    "t": "tôi",
    "m": "mày",
    "b": "bạn",
    "bn": "bạn",
    "vs": "với",
    "v": "vậy",
    "z": "vậy",
    "zậy": "vậy",
    "cx": "cũng",
    "cug": "cũng",
    "bt": "bình thường",
    "bth": "bình thường",
    "iu": "yêu",
    "thik": "thích",
    "thik": "thích",
    "r": "rồi",
    "rùi": "rồi",
    "lun": "luôn",
    "luon": "luôn",
    "ng": "người",
    "ngta": "người ta",
    "nta": "người ta",
    "sp": "sản phẩm",
    "ny": "người yêu",
    "nyc": "người yêu cũ",
    "gd": "gia đình",
    "gđ": "gia đình",
    "vn": "Việt Nam",
    "tq": "Trung Quốc",
    "ae": "anh em",
    "ce": "chị em",
    "ib": "nhắn tin",
    "cmt": "bình luận",
    "rep": "trả lời",
    "acc": "tài khoản",
    "ad": "admin",
    "đhs": "chẳng hiểu sao",
    "vcl": "vãi chưởng",
    "vl": "vãi luôn",
    "đm": "đậu xanh",
    "oke": "ok",
    "okela": "ok luôn",
    "j": "gì",
    "gi": "gì",
    "bik": "biết",
    "bit": "biết",
    "chx": "chưa",
    "ms": "mới",
    "lm": "làm",
    "ns": "nói",
    "nv": "như vậy",
    "kb": "kết bạn",
}

_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_EMOTICON_RE = re.compile(r"[:=;8][\-^']?[)DdpP(\[\]/\\|3]+|\)+|=\)+|:\(+|<3+")
_REPEAT_CHAR_RE = re.compile(r"([a-zA-Zà-ỹÀ-Ỹ])\1{2,}")
_MULTISPACE_RE = re.compile(r"\s+")


def normalize_teencode_offline(text: str, *, allow_emotion_tags: bool = False) -> str:
    """Deterministic Vietnamese teencode expansion (~90% coverage without API keys)."""
    if not text:
        return ""
    cleaned = _URL_RE.sub("", text)
    if allow_emotion_tags and re.search(r"=?\){3,}|haha|hihi|kaka", cleaned, re.IGNORECASE):
        cleaned = _EMOTICON_RE.sub(" [cười] ", cleaned)
    else:
        cleaned = _EMOTICON_RE.sub(" ", cleaned)

    # Collapse elongated endings like "điiiii" -> "đi"
    cleaned = _REPEAT_CHAR_RE.sub(r"\1", cleaned)

    # Replace whole tokens preserving punctuation
    def _replace_word(match: re.Match[str]) -> str:
        word = match.group(0)
        low = word.lower()
        if low in _VI_TEENCODE_MAP:
            repl = _VI_TEENCODE_MAP[low]
            if word[0].isupper() and repl:
                return repl[0].upper() + repl[1:]
            return repl
        return word

    cleaned = re.sub(r"\b[a-zA-Z0-9à-ỹÀ-ỸđĐ]+\b", _replace_word, cleaned)
    cleaned = re.sub(r"[^\w\s,.!?;:'\"“”\-()\[\]à-ỹÀ-ỸđĐ]", " ", cleaned)
    cleaned = _MULTISPACE_RE.sub(" ", cleaned).strip()
    if cleaned and cleaned[-1] not in ".!?":
        cleaned += "."
    return cleaned


def _minimal_tts_clean(text: str) -> str:
    """Strip unreadable raw URLs and collapse whitespace while leaving abbreviations untouched."""
    if not text:
        return ""
    cleaned = _URL_RE.sub("", text)
    cleaned = _MULTISPACE_RE.sub(" ", cleaned).strip()
    return cleaned


def normalize_segments_batch(
    segments: list[SegmentItem],
    *,
    gemini_api_key: str = "",
    gemini_model: str = "gemini-3.8-flash",
    include_emotion_cues: bool = False,
    use_offline: bool = True,
    use_ai: bool = True,
    settings: AppSettings | None = None,
    on_step_event: Callable[[str, str, str], None] | None = None,
) -> dict[str, str]:
    """Normalize Thread segments using layered Offline Dictionary and/or Gemini AI + Vision OCR."""
    result_map: dict[str, str] = {}
    if not segments:
        return result_map

    # Layer 1: Deterministic Offline Dictionary (if enabled)
    if use_offline:
        if on_step_event:
            on_step_event("offline_norm", "running", "Đang bung viết tắt bằng từ điển offline...")
        for seg in segments:
            base = normalize_teencode_offline(seg.raw_text, allow_emotion_tags=include_emotion_cues)
            result_map[seg.seg_id] = base or seg.raw_text.strip()
            seg.spoken_text = result_map[seg.seg_id]
        if on_step_event:
            on_step_event("offline_norm", "done", f"Đã xử lý {len(segments)} đoạn")
    else:
        for seg in segments:
            base = _minimal_tts_clean(seg.raw_text) or seg.raw_text.strip()
            result_map[seg.seg_id] = base
            seg.spoken_text = base
        if on_step_event:
            on_step_event("offline_norm", "skipped", "Đã tắt")

    # Layer 2: Gemini AI Contextual Normalizer + Vision OCR (if enabled)
    if not use_ai:
        if on_step_event:
            on_step_event("ai_norm", "skipped", "Đã tắt")
        return result_map

    ai_available = bool(gemini_api_key.strip()) or has_gemini_api_key(settings)
    if not ai_available:
        if on_step_event:
            on_step_event("ai_norm", "warning", "Thiếu API Key — giữ bản offline")
        return result_map

    if on_step_event:
        on_step_event("ai_norm", "running", "Đang chuẩn hóa lời đọc bằng Gemini AI...")

    try:
        gemini_map = _call_gemini_batch(
            segments,
            api_key=gemini_api_key.strip(),
            model=gemini_model.strip(),
            include_emotion_cues=include_emotion_cues,
            settings=settings,
        )
        applied = 0
        for seg in segments:
            if seg.seg_id in gemini_map and gemini_map[seg.seg_id].strip():
                seg.spoken_text = gemini_map[seg.seg_id].strip()
                result_map[seg.seg_id] = seg.spoken_text
                applied += 1
        if on_step_event:
            on_step_event("ai_norm", "done", f"Đã chuẩn hóa {applied}/{len(segments)} đoạn")
    except Exception as exc:
        logger.warning("Gemini chuẩn hóa viết tắt tạm lỗi (%s) — giữ kết quả hiện có.", exc)
        if on_step_event:
            short_reason = str(exc).split(".")[0][:38]
            fallback_note = (
                f"Giữ bản offline ({short_reason})"
                if use_offline
                else f"Giữ văn bản gốc ({short_reason})"
            )
            on_step_event("ai_norm", "warning", fallback_note)

    return result_map


def _call_gemini_batch(
    segments: list[SegmentItem],
    *,
    api_key: str,
    model: str,
    include_emotion_cues: bool,
    settings: AppSettings | None = None,
) -> dict[str, str]:
    emotion_rule = EMOTION_RULE_WITH_CUES if include_emotion_cues else EMOTION_RULE_NO_CUES
    prompt = GEMINI_NORMALIZE_PROMPT_TEMPLATE.format(emotion_rule=emotion_rule)

    items_payload = [{"seg_id": s.seg_id, "raw_text": s.raw_text} for s in segments]
    parts: list[dict] = [{"text": prompt + "\n\nDữ liệu:\n" + json.dumps(items_payload, ensure_ascii=False)}]

    # Attach root post image if present so Gemini Vision can transcribe chat memes like Video 2 (02:20)
    for seg in segments[:2]:
        for img_path_str in seg.image_locals[:1]:
            p = Path(img_path_str)
            if p.exists() and p.stat().st_size < 3_500_000:
                mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
                b64 = base64.b64encode(p.read_bytes()).decode("ascii")
                parts.append({"text": f"Ảnh đính kèm của đoạn {seg.seg_id}:"})
                parts.append({"inline_data": {"mime_type": mime, "data": b64}})

    parsed = generate_gemini_json(
        parts,
        settings=settings,
        api_key=api_key,
        model=model,
        temperature=0.2,
        timeout=38.0,
    )
    if isinstance(parsed, dict):
        return {str(k): str(v) for k, v in parsed.items()}
    return {}

