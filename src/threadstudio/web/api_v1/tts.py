"""HTTP route handlers for `/api/v1/tts/*` (synchronous TTS catalog & synthesis)."""
from __future__ import annotations

import asyncio

from aiohttp import web

from ...services.tts_service import TTSService
from ...tts.router import format_tts_error
from .errors import ExternalServiceError, ValidationError, parse_json_object, utf8_json_response


def register_tts_v1_routes(app: web.Application, tts_service: TTSService) -> None:
    async def handle_list_voices(request: web.Request) -> web.Response:
        provider = request.query.get("provider", "").strip() or None
        payload = await asyncio.to_thread(tts_service.list_voices, provider=provider)
        return utf8_json_response(payload, status=200)

    async def handle_synthesize(request: web.Request) -> web.Response:
        body = await parse_json_object(request)

        text = str(body.get("text") or "").strip()
        voice_id = str(body.get("voice_id") or "").strip()
        raw_speed = body.get("speed")

        speed: float | None = None
        if raw_speed is not None:
            try:
                speed = float(raw_speed)
            except (TypeError, ValueError) as exc:
                raise ValidationError("Trường 'speed' phải là số thực (VD: 1.0, 1.25).") from exc

        try:
            result = await asyncio.to_thread(
                tts_service.synthesize_sync,
                text=text,
                voice_id=voice_id,
                speed=speed,
            )
        except ValueError:
            raise
        except Exception as exc:
            raise ExternalServiceError(
                format_tts_error(exc),
                code="TTS_SYNTHESIS_FAILED",
            ) from exc

        return utf8_json_response(result, status=200)

    app.router.add_get("/api/v1/tts/voices", handle_list_voices)
    app.router.add_post("/api/v1/tts/synthesize", handle_synthesize)
