"""Unified Gemini REST client with live config resolution, JSON schema parsing, and resilient failover."""
from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any
import urllib.error
import urllib.request

from ..core.config import AppSettings, project_root
from ..services.browser_provider import load_dotenv_if_present

logger = logging.getLogger("threadstudio.ai")

DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
RETIRED_GEMINI_MODELS = {"gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash", "gemini-1.5-pro"}
FALLBACK_GEMINI_MODELS = ("gemini-3.8-flash", "gemini-3-flash-preview", "gemini-3.1-flash-lite")

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class GeminiClientError(RuntimeError):
    """Raised when Gemini API cannot fulfill a request."""

    def __init__(self, message: str, *, status_code: int = 0, missing_key: bool = False) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.missing_key = missing_key


def _normalize_model_name(model_name: str) -> str:
    cleaned = (model_name or "").strip()
    if cleaned.startswith("models/"):
        cleaned = cleaned[len("models/") :]
    if not cleaned or cleaned in RETIRED_GEMINI_MODELS:
        return DEFAULT_GEMINI_MODEL
    return cleaned


def resolve_gemini_credentials(
    settings: AppSettings | None = None,
    *,
    api_key: str = "",
    model: str = "",
) -> tuple[str, str]:
    """Resolve (api_key, model) with live reload from settings.json and .env fallback."""
    load_dotenv_if_present()

    resolved_key = (api_key or "").strip()
    resolved_model = (model or "").strip()

    # Check live user_data/settings.json first for runtime updates without server restart
    cfg_path = project_root() / "user_data" / "settings.json"
    disk_key = ""
    disk_model = ""
    if cfg_path.is_file():
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                disk_key = str(raw.get("gemini_api_key") or "").strip()
                disk_model = str(raw.get("gemini_model") or "").strip()
        except Exception:
            pass

    if not resolved_key:
        if settings is not None and settings.gemini_api_key.strip():
            resolved_key = settings.gemini_api_key.strip()
        elif disk_key:
            resolved_key = disk_key
        else:
            resolved_key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()

    if not resolved_model:
        if disk_model and disk_model not in RETIRED_GEMINI_MODELS:
            resolved_model = disk_model
        elif settings is not None and settings.gemini_model.strip():
            resolved_model = settings.gemini_model.strip()
        else:
            resolved_model = (os.environ.get("GEMINI_MODEL") or "").strip()

    return resolved_key, _normalize_model_name(resolved_model)


def has_gemini_api_key(settings: AppSettings | None = None) -> bool:
    key, _ = resolve_gemini_credentials(settings)
    return bool(key)


def _extract_json_payload(raw_text: str) -> Any:
    cleaned = _CODE_FENCE_RE.sub("", (raw_text or "").strip()).strip()
    if not cleaned:
        raise ValueError("Gemini trả về nội dung rỗng.")
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            return json.loads(cleaned[start : end + 1])
        raise


def generate_gemini_json(
    parts: list[dict[str, Any]],
    *,
    settings: AppSettings | None = None,
    api_key: str = "",
    model: str = "",
    temperature: float = 0.3,
    timeout: float = 12.0,
    max_retries: int = 1,
) -> Any:
    """Invoke Gemini generateContent expecting JSON output, prioritizing gemini-3.8-flash with smart failover."""
    resolved_key, primary_model = resolve_gemini_credentials(settings, api_key=api_key, model=model)
    if not resolved_key:
        raise GeminiClientError(
            "Chưa cấu hình Gemini API Key (trong user_data/settings.json hoặc biến GEMINI_API_KEY trong .env).",
            missing_key=True,
        )

    candidate_models: list[str] = [primary_model]
    for fb in FALLBACK_GEMINI_MODELS:
        if fb not in candidate_models:
            candidate_models.append(fb)

    body_bytes = json.dumps(
        {
            "contents": [{"parts": parts}],
            "generationConfig": {
                "temperature": temperature,
                "responseMimeType": "application/json",
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")

    last_err: Exception | None = None
    for idx_m, model_name in enumerate(candidate_models):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={resolved_key}"
        attempts = max(1, max_retries)
        for attempt in range(attempts):
            req = urllib.request.Request(
                url,
                data=body_bytes,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    raw = json.loads(resp.read().decode("utf-8"))
                candidates = raw.get("candidates") or []
                if not candidates:
                    raise GeminiClientError("Gemini không trả về kết quả (nội dung có thể bị bộ lọc chặn).")
                cand_parts = ((candidates[0].get("content") or {}).get("parts") or [])
                cand_text = "".join(str(p.get("text") or "") for p in cand_parts if isinstance(p, dict))
                if idx_m > 0:
                    logger.info("Đã hoàn tất yêu cầu Gemini qua model dự phòng '%s' (do '%s' quá tải).", model_name, primary_model)
                return _extract_json_payload(cand_text)
            except urllib.error.HTTPError as http_exc:
                err_body = ""
                try:
                    err_body = http_exc.read().decode("utf-8", errors="ignore")[:260]
                except Exception:
                    pass

                if http_exc.code in (400, 401, 403):
                    raise GeminiClientError(
                        f"Lỗi xác thực hoặc tham số Gemini API (HTTP {http_exc.code}). Hãy kiểm tra lại API Key.",
                        status_code=http_exc.code,
                    ) from http_exc

                if http_exc.code in (404, 429, 500, 502, 503, 504):
                    logger.warning(
                        "Model Gemini '%s' trả về HTTP %d (%s) — chuyển thử phương án tiếp theo...",
                        model_name,
                        http_exc.code,
                        err_body[:100].replace("\n", " "),
                    )
                    last_err = GeminiClientError(
                        f"Model '{model_name}' phản hồi HTTP {http_exc.code}.",
                        status_code=http_exc.code,
                    )
                    if attempt + 1 < attempts and http_exc.code != 404:
                        time.sleep(0.8 * (attempt + 1))
                        continue
                    break

                last_err = GeminiClientError(
                    f"Lỗi HTTP {http_exc.code} từ Gemini API.",
                    status_code=http_exc.code,
                )
                break
            except Exception as exc:
                logger.warning(
                    "Model Gemini '%s' quá thời gian chờ / lỗi kết nối (%s) — chuyển thử phương án tiếp theo...",
                    model_name,
                    exc,
                )
                last_err = GeminiClientError(f"Model '{model_name}' quá thời gian chờ ({type(exc).__name__}).")
                if attempt + 1 < attempts:
                    time.sleep(0.6)
                    continue
                break

    if isinstance(last_err, GeminiClientError):
        raise last_err
    raise GeminiClientError(f"Không thể gọi Gemini API: {last_err}")
