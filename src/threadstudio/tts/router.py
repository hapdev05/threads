"""Unified Multi-Engine TTS Router (K07VN/capcut-tts-api + Edge-TTS + pnnbao97/VieNeu-TTS)."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from functools import lru_cache
import json
import logging
from pathlib import Path
import random
import re
import subprocess
import threading
import time
from typing import Callable
import urllib.request
import wave

from ..core.ffmpeg_utils import get_ffmpeg_cmd
from ..core.models import SegmentItem, VoiceAssignMode, ensure_root_first

logger = logging.getLogger("threadstudio.tts")

# Global rate-limiter across all concurrent jobs to prevent CapCut SAMI `40200011 ExceededQPSQuota`
_CAPCUT_GLOBAL_SEM = threading.Semaphore(2)
_CAPCUT_PACING_LOCK = threading.Lock()
_LAST_CAPCUT_CALL_TS = 0.0
_MIN_CAPCUT_INTERVAL_SEC = 0.28


class TTSAbortedError(RuntimeError):
    """Raised when a TTS batch is cooperatively paused or cancelled."""


def _pace_capcut_dispatch() -> None:
    global _LAST_CAPCUT_CALL_TS
    with _CAPCUT_PACING_LOCK:
        now = time.monotonic()
        wait_sec = _MIN_CAPCUT_INTERVAL_SEC - (now - _LAST_CAPCUT_CALL_TS)
        if wait_sec > 0:
            time.sleep(wait_sec)
        _LAST_CAPCUT_CALL_TS = time.monotonic()


def format_tts_error(exc: Exception) -> str:
    """Sanitize raw CapCut/Edge/FFmpeg exception payloads into concise Vietnamese messages."""
    raw = str(exc or "").strip()
    if "ExceededQPSQuota" in raw or "40200011" in raw:
        return "Vượt giới hạn tốc độ đọc giọng CapCut (QPS Quota) — bấm Thử lại để đọc tiếp các câu còn thiếu."
    if "timeout" in raw.lower() or "timed out" in raw.lower():
        return "Quá thời gian chờ phản hồi từ máy chủ tạo giọng đọc (Timeout)."
    # Strip verbose Python dict dumps like `{'ret': '0', ...}`
    raw_no_dict = re.sub(r"\{['\"].+\}", "", raw).strip(" :-")
    cleaned = raw_no_dict or raw
    return cleaned[:120] + ("…" if len(cleaned) > 120 else "")


def _is_male_voice_hint(voice_str: str) -> bool:
    low = (voice_str or "").lower()
    if "female" in low and "male_" not in low.replace("female_", ""):
        return False
    return any(
        k in low
        for k in ("bv075", "bv560", "multi_male", "namminh", "hải đăng", "thiện minh", "adam", "_male")
    )


def _normalize_author_key(seg: SegmentItem) -> str:
    """Return a canonical author identifier for speaker-consistent voice assignment."""
    cleaned = (seg.username or "").strip().lstrip("@").lower()
    if not cleaned or cleaned in {"threads_user", "unknown"}:
        return f"__anon:{seg.seg_id}"
    return cleaned


def _describe_capcut_voice(voice_type: str, display_name: str) -> str:
    """Build a concise Vietnamese description for a CapCut voice option."""
    gender = "Giọng nam" if _is_male_voice_hint(voice_type) or _is_male_voice_hint(display_name) else "Giọng nữ"
    if "felipe" in voice_type.lower():
        return f"{gender} tiếng Việt (CapCut TTS), âm sắc lơ lớ / phong cách ngoại quốc, hợp nội dung giải trí."
    return f"{gender} tiếng Việt (CapCut TTS), tự nhiên, phù hợp đọc nội dung ngắn và video mạng xã hội."


@lru_cache(maxsize=1)
def _cached_capcut_voices() -> tuple[VoiceOption, ...]:
    items: list[VoiceOption] = []
    try:
        from capcut_tts_api import CapCutClient

        client = CapCutClient(timeout=15)
        for v in client.list_voices(lang="vi-VN"):
            if "Neural" in v.voice_type:
                continue
            disp_name = v.display_name.strip()
            if "felipe" in v.voice_type:
                disp_name += " (Lơ lớ / Foreign Accent)"
            items.append(
                VoiceOption(
                    full_id=f"capcut:{v.voice_type}",
                    provider="capcut",
                    raw_voice=v.voice_type,
                    display_name=f"{disp_name} ({v.voice_type})",
                    badge="CapCut",
                    description=_describe_capcut_voice(v.voice_type, disp_name),
                )
            )
    except Exception:
        pass
    return tuple(items)


@dataclass(frozen=True)
class VoiceOption:
    full_id: str        # e.g. "capcut:BV421_vivn_streaming", "edge:vi-VN-HoaiMyNeural", "vieneu:Ngọc Huyền"
    provider: str       # "capcut" | "edge" | "vieneu"
    raw_voice: str
    display_name: str
    badge: str
    description: str = ""


_EDGE_VOICES: list[VoiceOption] = [
    VoiceOption(
        "edge:vi-VN-HoaiMyNeural",
        "edge",
        "vi-VN-HoaiMyNeural",
        "Hoài My — Nữ Miền Nam (Edge Free)",
        "Edge",
        "Giọng nữ miền Nam miễn phí từ Microsoft Edge Neural, phát âm rõ ràng, ổn định, hỗ trợ chỉnh tốc độ trực tiếp.",
    ),
    VoiceOption(
        "edge:vi-VN-NamMinhNeural",
        "edge",
        "vi-VN-NamMinhNeural",
        "Nam Minh — Nam Miền Bắc (Edge Free)",
        "Edge",
        "Giọng nam miền Bắc miễn phí từ Microsoft Edge Neural, trầm ấm, mạch lạc, phù hợp tin tức và thuyết minh.",
    ),
]

_VIENEU_PRESETS: list[VoiceOption] = [
    VoiceOption(
        "vieneu:Ngọc Huyền",
        "vieneu",
        "Ngọc Huyền",
        "Ngọc Huyền — Nữ Kể Chuyện (VieNeu)",
        "VieNeu",
        "Giọng nữ kể chuyện truyền cảm (VieNeu TTS), phù hợp đọc tâm sự, truyện ngắn và bình luận dài.",
    ),
    VoiceOption(
        "vieneu:Hải Đăng",
        "vieneu",
        "Hải Đăng",
        "Hải Đăng — Nam Trầm Ấm (VieNeu)",
        "VieNeu",
        "Giọng nam trầm ấm (VieNeu TTS), nhịp điệu điềm tĩnh, phù hợp phân tích và chia sẻ.",
    ),
    VoiceOption(
        "vieneu:Thiện Minh",
        "vieneu",
        "Thiện Minh",
        "Thiện Minh — Nam Trẻ Trung (VieNeu)",
        "VieNeu",
        "Giọng nam trẻ trung, năng động (VieNeu TTS), hợp nội dung review và bình luận mạng xã hội.",
    ),
    VoiceOption(
        "vieneu:Adam bựa",
        "vieneu",
        "Adam bựa",
        "Adam Bựa — Đọc Comment Hài (VieNeu)",
        "VieNeu",
        "Giọng nam biểu cảm hài hước (VieNeu TTS), tối ưu cho bình luận dí dỏm và nội dung giải trí.",
    ),
    VoiceOption(
        "vieneu:__clone__",
        "vieneu",
        "__clone__",
        "Giọng Nhân Bản Riêng (3–8s Clone)",
        "VieNeu Clone",
        "Nhân bản giọng nói tùy chỉnh từ file mẫu 3–8 giây qua VieNeu TTS (yêu cầu cấu hình file mẫu).",
    ),
]


@dataclass(frozen=True)
class _ProviderSpec:
    """Internal strategy descriptor for a registered TTS provider."""

    synth_fn: Callable[[str, str, Path, float, Callable[[], bool] | None], None]
    uses_native_speed: bool = False


class TTSRouter:
    """Thread-safe multi-provider Vietnamese TTS engine with automatic WAV normalization."""

    def __init__(
        self,
        *,
        capcut_device_json: str = "",
        vieneu_endpoint: str = "",
        vieneu_clone_ref_audio: str = "",
        vieneu_clone_ref_text: str = "",
    ) -> None:
        self.capcut_device_json = capcut_device_json
        self.vieneu_endpoint = vieneu_endpoint.strip()
        self.vieneu_clone_ref_audio = vieneu_clone_ref_audio.strip()
        self.vieneu_clone_ref_text = vieneu_clone_ref_text.strip()
        self._vieneu_sdk = None
        self._providers: dict[str, _ProviderSpec] = {}
        self._register_default_providers()

    def _register_default_providers(self) -> None:
        self.register_provider(
            "capcut",
            lambda text, voice, dest, _speed, should_abort: self._synth_capcut(
                text, voice, dest, should_abort=should_abort
            ),
            uses_native_speed=False,
        )
        self.register_provider(
            "edge",
            lambda text, voice, dest, speed, _should_abort: self._synth_edge(
                text, voice, dest, speed=speed
            ),
            uses_native_speed=True,
        )
        self.register_provider(
            "vieneu",
            lambda text, voice, dest, _speed, _should_abort: self._synth_vieneu(
                text, voice, dest
            ),
            uses_native_speed=False,
        )

    def register_provider(
        self,
        provider_id: str,
        synth_fn: Callable[[str, str, Path, float, Callable[[], bool] | None], None],
        *,
        uses_native_speed: bool = False,
    ) -> None:
        """Register or override a TTS provider strategy (Open/Closed extensibility)."""
        clean_id = (provider_id or "").strip().lower()
        if not clean_id:
            raise ValueError("provider_id không được để trống.")
        self._providers[clean_id] = _ProviderSpec(
            synth_fn=synth_fn,
            uses_native_speed=uses_native_speed,
        )

    @staticmethod
    def available_voices() -> list[VoiceOption]:
        voices: list[VoiceOption] = list(_cached_capcut_voices())
        voices.extend(_EDGE_VOICES)
        voices.extend(_VIENEU_PRESETS)
        return voices

    @staticmethod
    def vieneu_installed() -> bool:
        try:
            import vieneu  # noqa: F401
            return True
        except Exception:
            return False

    def assign_voices(
        self,
        segments: list[SegmentItem],
        pool: list[str],
        mode: str = VoiceAssignMode.RANDOM.value,
    ) -> None:
        """Assign voices deterministically per unique author so the same user keeps one voice."""
        usable = [v for v in pool if v] or ["capcut:BV421_vivn_streaming", "capcut:BV075_streaming"]

        # Pass 1: preserve already-valid voices (e.g. checkpoint resume / manual override) per author
        voice_by_author: dict[str, str] = {}
        for seg in segments:
            if seg.voice_id and seg.voice_id in usable:
                voice_by_author.setdefault(_normalize_author_key(seg), seg.voice_id)

        # Pass 2: reuse existing author voice or pick a new one for each unseen author
        author_idx = len(voice_by_author)
        last_picked = ""
        for seg in segments:
            author_key = _normalize_author_key(seg)
            if seg.voice_id and seg.voice_id in usable:
                voice_by_author.setdefault(author_key, seg.voice_id)
                last_picked = seg.voice_id
                continue

            if author_key in voice_by_author:
                seg.voice_id = voice_by_author[author_key]
                last_picked = seg.voice_id
                continue

            if mode == VoiceAssignMode.SINGLE.value or len(usable) == 1:
                picked = usable[0]
            elif mode == VoiceAssignMode.ROUND_ROBIN.value:
                picked = usable[author_idx % len(usable)]
            else:
                choices = [v for v in usable if v != last_picked] or usable
                picked = random.choice(choices)

            author_idx += 1
            voice_by_author[author_key] = picked
            seg.voice_id = picked
            last_picked = picked

    def synthesize_single(
        self,
        text: str,
        voice_full_id: str,
        out_wav: Path,
        *,
        speed: float = 1.20,
        should_abort: Callable[[], bool] | None = None,
    ) -> float:
        """Synthesize one text snippet into a 44.1kHz stereo WAV with cross-provider failover."""
        if should_abort and should_abort():
            raise TTSAbortedError("Đã dừng tạo giọng đọc.")

        out_wav.parent.mkdir(parents=True, exist_ok=True)
        raw_tmp = out_wav.with_suffix(".raw_tts.mp3")
        provider, _, raw_voice = voice_full_id.partition(":")
        if not raw_voice:
            provider, raw_voice = "edge", "vi-VN-HoaiMyNeural"

        clean_text = text.strip() or "..."
        used_native_speed = False
        is_male = _is_male_voice_hint(raw_voice)
        fallback_edge_voice = "vi-VN-NamMinhNeural" if is_male else "vi-VN-HoaiMyNeural"
        fallback_cc_voice = "BV075_streaming" if is_male else "BV421_vivn_streaming"

        primary_spec = self._providers.get(provider.lower()) or self._providers["edge"]
        fallback_provider = "edge" if provider.lower() == "capcut" else "capcut"
        fallback_voice = fallback_edge_voice if fallback_provider == "edge" else fallback_cc_voice
        fallback_spec = self._providers[fallback_provider]

        try:
            primary_spec.synth_fn(clean_text, raw_voice, raw_tmp, speed, should_abort)
            used_native_speed = primary_spec.uses_native_speed
        except TTSAbortedError:
            raise
        except Exception as primary_exc:
            if should_abort and should_abort():
                raise TTSAbortedError("Đã dừng tạo giọng đọc.") from primary_exc
            try:
                if provider.lower() == "capcut":
                    # Cross-provider fallback to Edge-TTS so CapCut QPS quota locks never fail a job!
                    logger.warning(
                        "CapCut TTS (%s) lỗi (%s) — chuyển đoạn này sang giọng dự phòng Edge (%s).",
                        raw_voice,
                        format_tts_error(primary_exc),
                        fallback_voice,
                    )
                fallback_spec.synth_fn(clean_text, fallback_voice, raw_tmp, speed, should_abort)
                used_native_speed = fallback_spec.uses_native_speed
            except TTSAbortedError:
                raise
            except Exception as secondary_exc:
                raise RuntimeError(format_tts_error(primary_exc or secondary_exc)) from secondary_exc

        if should_abort and should_abort():
            raw_tmp.unlink(missing_ok=True)
            raise TTSAbortedError("Đã dừng tạo giọng đọc.")

        effective_speed = 1.0 if used_native_speed else speed
        _normalize_to_wav(raw_tmp, out_wav, speed=effective_speed)
        try:
            raw_tmp.unlink(missing_ok=True)
        except Exception:
            pass
        return wav_duration_sec(out_wav)

    def synthesize_segments_parallel(
        self,
        segments: list[SegmentItem],
        audio_dir: Path,
        *,
        speed: float = 1.20,
        max_workers: int = 4,
        on_progress: Callable[[int, int], None] | None = None,
        reuse_existing: bool = True,
        should_abort: Callable[[], bool] | None = None,
    ) -> float:
        """Synthesize enabled segments concurrently (reusing cached WAVs on resume) and build timeline."""
        audio_dir.mkdir(parents=True, exist_ok=True)
        ordered = ensure_root_first(segments)
        enabled = [s for s in ordered if s.enabled and (s.spoken_text.strip() or s.raw_text.strip())]
        if not enabled:
            raise RuntimeError("Không có đoạn nội dung nào được bật để tạo giọng đọc.")

        total = len(enabled)
        completed = 0
        pending_items: list[tuple[int, SegmentItem, Path, str]] = []

        for idx, seg in enumerate(enabled):
            if should_abort and should_abort():
                raise TTSAbortedError("Đã dừng tạo giọng đọc.")
            txt = seg.spoken_text.strip() or seg.raw_text.strip()
            wav_path = audio_dir / f"{idx:02d}_{seg.seg_id}.wav"
            if reuse_existing and wav_path.is_file() and wav_path.stat().st_size > 1024:
                try:
                    cached_dur = wav_duration_sec(wav_path)
                    if cached_dur >= 0.25:
                        seg.audio_wav_path = str(wav_path)
                        seg.duration_sec = round(max(0.4, cached_dur), 3)
                        completed += 1
                        if on_progress:
                            on_progress(completed, total)
                        continue
                except Exception:
                    pass
            pending_items.append((idx, seg, wav_path, txt))

        if pending_items:
            pool = ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(pending_items))))
            try:
                futs = {
                    pool.submit(
                        self.synthesize_single,
                        txt,
                        seg.voice_id,
                        wav_path,
                        speed=speed,
                        should_abort=should_abort,
                    ): (seg, wav_path)
                    for _idx, seg, wav_path, txt in pending_items
                }

                for fut in as_completed(futs):
                    if should_abort and should_abort():
                        pool.shutdown(wait=False, cancel_futures=True)
                        raise TTSAbortedError("Đã dừng tạo giọng đọc.")
                    seg, wav_path = futs[fut]
                    dur = fut.result()
                    seg.audio_wav_path = str(wav_path)
                    seg.duration_sec = round(max(0.4, dur), 3)
                    completed += 1
                    if on_progress:
                        on_progress(completed, total)
            except Exception:
                pool.shutdown(wait=False, cancel_futures=True)
                raise
            else:
                pool.shutdown(wait=True)

        # Build timeline timestamps in strict root-first order with a natural 0.18s breather pause
        pause_sec = 0.18
        cursor = 0.0
        for i, seg in enumerate(enabled):
            seg.start_sec = round(cursor, 3)
            extra = pause_sec if i < len(enabled) - 1 else 0.25
            seg.end_sec = round(cursor + seg.duration_sec + extra, 3)
            cursor = seg.end_sec

        return round(cursor, 3)

    # ---- Provider implementations ----

    def _synth_capcut(
        self,
        text: str,
        voice_type: str,
        dest: Path,
        *,
        should_abort: Callable[[], bool] | None = None,
    ) -> None:
        from capcut_tts_api import CapCutClient

        device_arg = self.capcut_device_json if self.capcut_device_json and Path(self.capcut_device_json).exists() else None
        max_attempts = 3
        last_exc: Exception | None = None

        for attempt in range(max_attempts):
            if should_abort and should_abort():
                raise TTSAbortedError("Đã dừng tạo giọng đọc.")
            with _CAPCUT_GLOBAL_SEM:
                if should_abort and should_abort():
                    raise TTSAbortedError("Đã dừng tạo giọng đọc.")
                _pace_capcut_dispatch()
                try:
                    client = CapCutClient(device=device_arg, timeout=35)
                    result = client.generate_speech(text, voice=voice_type, timeout=90)
                    client.download_tts_audio(result, str(dest))
                    if not dest.exists() or dest.stat().st_size < 100:
                        raise RuntimeError(f"CapCut TTS trả về file rỗng cho giọng {voice_type}")
                    return
                except Exception as exc:
                    last_exc = exc
                    raw_msg = str(exc)
                    is_qps = "ExceededQPSQuota" in raw_msg or "40200011" in raw_msg or "429" in raw_msg
                    if attempt + 1 >= max_attempts:
                        break
                    backoff = (1.25 * (2 ** attempt) if is_qps else 0.9 * (attempt + 1)) + random.uniform(0.12, 0.45)

            # Sleep OUTSIDE the semaphore so other non-throttled tasks or abort checks proceed smoothly
            end_sleep = time.monotonic() + backoff
            while time.monotonic() < end_sleep:
                if should_abort and should_abort():
                    raise TTSAbortedError("Đã dừng tạo giọng đọc.")
                time.sleep(min(0.2, max(0.02, end_sleep - time.monotonic())))

        if last_exc is not None:
            raise last_exc
        raise RuntimeError("Không thể gọi CapCut TTS.")

    def _synth_edge(self, text: str, voice_name: str, dest: Path, *, speed: float = 1.20) -> None:
        import edge_tts

        pct = int(round((speed - 1.0) * 100))
        rate_str = f"{pct:+d}%"

        async def _run() -> None:
            comm = edge_tts.Communicate(text=text, voice=voice_name, rate=rate_str)
            await comm.save(str(dest))

        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(_run())
        finally:
            loop.close()

    def _synth_vieneu(self, text: str, preset_name: str, dest: Path) -> None:
        # Option A: Local HTTP endpoint (e.g. vieneu webui / FastAPI)
        if self.vieneu_endpoint:
            payload = {"text": text, "voice": preset_name}
            if preset_name == "__clone__" and self.vieneu_clone_ref_audio:
                payload["ref_audio"] = self.vieneu_clone_ref_audio
                payload["ref_text"] = self.vieneu_clone_ref_text
            req = urllib.request.Request(
                self.vieneu_endpoint.rstrip("/") + "/tts",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                dest.write_bytes(resp.read())
            return

        # Option B: On-device Python SDK (pnnbao97/VieNeu-TTS)
        from vieneu import Vieneu

        if self._vieneu_sdk is None:
            self._vieneu_sdk = Vieneu()

        if preset_name == "__clone__" and self.vieneu_clone_ref_audio:
            audio = self._vieneu_sdk.infer(
                text=text,
                ref_audio=self.vieneu_clone_ref_audio,
                ref_text=self.vieneu_clone_ref_text or None,
            )
        else:
            audio = self._vieneu_sdk.infer(text=text, voice=preset_name)
        self._vieneu_sdk.save(audio, str(dest))


def _normalize_to_wav(src: Path, dst_wav: Path, *, speed: float = 1.0) -> None:
    """Convert MP3/WAV to 44.1kHz 16-bit stereo WAV, apply speed & loudness normalization."""
    filters: list[str] = []
    clamped = max(0.5, min(2.0, float(speed)))
    if abs(clamped - 1.0) > 0.02:
        filters.append(f"atempo={clamped:.3f}")
    # Trim dead trailing silence while keeping natural cadence, normalize loudness
    filters.append("dynaudnorm=f=150:g=15")
    af = ",".join(filters)

    cmd = [
        get_ffmpeg_cmd(), "-y",
        "-i", str(src),
        "-af", af,
        "-ar", "44100",
        "-ac", "2",
        "-c:a", "pcm_s16le",
        str(dst_wav),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if res.returncode != 0 or not dst_wav.exists():
        raise RuntimeError(f"FFmpeg audio normalize failed: {res.stderr[-300:]}")


def wav_duration_sec(wav_path: Path) -> float:
    with wave.open(str(wav_path), "rb") as wf:
        frames = wf.getnframes()
        rate = wf.getframerate()
        return frames / float(rate) if rate else 0.0
