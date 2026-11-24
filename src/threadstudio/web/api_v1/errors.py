"""Structured error types and middleware for `/api/v1/*` endpoints."""
from __future__ import annotations

from functools import partial
import json
import logging
from typing import Any

from aiohttp import web

logger = logging.getLogger("threadstudio.web.api_v1")

_UTF8_JSON_DUMPS = partial(json.dumps, ensure_ascii=False)


def utf8_json_response(data: Any, *, status: int = 200) -> web.Response:
    """Return an aiohttp JSON response with readable UTF-8 characters (no \\uXXXX escaping)."""
    return web.json_response(data, status=status, dumps=_UTF8_JSON_DUMPS)


class ApiError(Exception):
    """Base structured API error mapped automatically to a JSON response."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details or {}


class ValidationError(ApiError):
    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__("VALIDATION_ERROR", message, status=400, details=details)


class ExternalServiceError(ApiError):
    def __init__(self, message: str, *, code: str = "EXTERNAL_SERVICE_ERROR", details: dict[str, Any] | None = None) -> None:
        super().__init__(code, message, status=502, details=details)


async def parse_json_object(request: web.Request) -> dict[str, Any]:
    """Read and validate that the request body is a JSON object."""
    try:
        body = await request.json()
    except Exception as exc:
        raise ValidationError("JSON body không hợp lệ.") from exc
    if not isinstance(body, dict):
        raise ValidationError("Payload phải là một JSON object.")
    return body


@web.middleware
async def api_v1_error_middleware(request: web.Request, handler):
    """Uniform JSON error envelope scoped strictly to `/api/v1/*` routes."""
    if not request.path.startswith("/api/v1/"):
        return await handler(request)

    try:
        return await handler(request)
    except web.HTTPException:
        raise
    except ApiError as exc:
        return utf8_json_response(
            {
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                }
            },
            status=exc.status,
        )
    except ValueError as exc:
        return utf8_json_response(
            {
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": str(exc),
                    "details": {},
                }
            },
            status=400,
        )
    except Exception as exc:
        logger.exception("Unhandled error in %s %s", request.method, request.path)
        return utf8_json_response(
            {
                "error": {
                    "code": "INTERNAL_ERROR",
                    "message": str(exc) or "Đã xảy ra lỗi nội bộ khi xử lý yêu cầu.",
                    "details": {},
                }
            },
            status=500,
        )
