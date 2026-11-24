"""HTTP route handlers for `/api/v1/threads/*` (synchronous Threads scraping)."""
from __future__ import annotations

import asyncio

from aiohttp import web

from ...core.models import CommentMode
from ...services.threads_service import ThreadsService
from ..v2.ranking import MIN_COMMENT_LIKES
from ..v2.scraper import DEFAULT_SCROLL_ROUNDS
from .errors import ExternalServiceError, ValidationError, parse_json_object, utf8_json_response


def _parse_optional_int(raw: object, *, field: str, default: int) -> int:
    if raw is None:
        return default
    try:
        return int(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"Trường '{field}' phải là số nguyên.") from exc


def register_threads_v1_routes(app: web.Application, threads_service: ThreadsService) -> None:
    async def handle_scrape_threads(request: web.Request) -> web.Response:
        body = await parse_json_object(request)

        url = str(body.get("url") or "").strip()
        comment_mode = str(body.get("comment_mode") or CommentMode.TOP_LIKES_WITH_AUTHOR.value).strip()
        max_comments = _parse_optional_int(body.get("max_comments"), field="max_comments", default=8)
        min_likes = _parse_optional_int(body.get("min_likes"), field="min_likes", default=MIN_COMMENT_LIKES)
        scroll_rounds = _parse_optional_int(body.get("scroll_rounds"), field="scroll_rounds", default=DEFAULT_SCROLL_ROUNDS)

        try:
            result = await asyncio.to_thread(
                threads_service.scrape_sync,
                url,
                comment_mode=comment_mode,
                max_comments=max_comments,
                min_likes=min_likes,
                scroll_rounds=scroll_rounds,
            )
        except ValueError:
            raise
        except Exception as exc:
            raise ExternalServiceError(
                f"Không thể cào dữ liệu Threads: {exc}",
                code="THREADS_SCRAPE_FAILED",
            ) from exc

        return utf8_json_response(result, status=200)

    app.router.add_post("/api/v1/threads/scrape", handle_scrape_threads)
