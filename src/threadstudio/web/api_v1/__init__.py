"""Modular Local API v1 package (`/api/v1/threads/*`, `/api/v1/tts/*`)."""
from __future__ import annotations

from aiohttp import web

from ...services.threads_service import ThreadsService
from ...services.tts_service import TTSService
from .errors import ApiError, ExternalServiceError, ValidationError, api_v1_error_middleware
from .threads import register_threads_v1_routes
from .tts import register_tts_v1_routes


def register_api_v1_routes(
    app: web.Application,
    *,
    threads_service: ThreadsService,
    tts_service: TTSService,
) -> None:
    """Mount all `/api/v1/*` domain routers onto the aiohttp application."""
    register_threads_v1_routes(app, threads_service)
    register_tts_v1_routes(app, tts_service)


__all__ = [
    "ApiError",
    "ExternalServiceError",
    "ValidationError",
    "api_v1_error_middleware",
    "register_api_v1_routes",
]
