"""Standalone synchronous Threads scraping service with in-project media storage and relative paths."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import threading
from typing import TYPE_CHECKING, Any, Callable
from urllib.parse import urlparse
import uuid

from ..core.config import project_root
from ..core.models import CommentMode

if TYPE_CHECKING:
    from ..web.v2.models import ScrapedThread, ThreadNode

DEFAULT_MIN_COMMENT_LIKES = 2
DEFAULT_SCROLL_ROUNDS = 7

_ALLOWED_THREADS_HOSTS = {
    "threads.net",
    "www.threads.net",
    "threads.com",
    "www.threads.com",
}

_VALID_COMMENT_MODES = {m.value for m in CommentMode}


def _to_relative_posix(path_str: str, base_dir: Path) -> str:
    """Convert an absolute path inside `base_dir` into a clean relative POSIX path."""
    raw = (path_str or "").strip()
    if not raw:
        return ""
    p = Path(raw)
    try:
        return p.resolve().relative_to(base_dir.resolve()).as_posix()
    except ValueError:
        return p.as_posix()


def _relativize_node_paths(node: ThreadNode, base_dir: Path) -> None:
    if node.avatar_local:
        node.avatar_local = _to_relative_posix(node.avatar_local, base_dir)
    for asset in node.media:
        if asset.local_path:
            asset.local_path = _to_relative_posix(asset.local_path, base_dir)
    for child in node.children:
        _relativize_node_paths(child, base_dir)


_URL_KEYS = {"url", "avatar_url", "source_url"}


def _strip_url_fields(payload: Any) -> Any:
    """Recursively remove remote URL fields from a serialized thread dict to keep API JSON compact."""
    if isinstance(payload, dict):
        return {
            k: _strip_url_fields(v)
            for k, v in payload.items()
            if k not in _URL_KEYS and not k.endswith("_url")
        }
    if isinstance(payload, list):
        return [_strip_url_fields(item) for item in payload]
    return payload


def _relativize_thread_paths(thread: ScrapedThread, base_dir: Path) -> None:
    _relativize_node_paths(thread.root, base_dir)
    for node in thread.author_comments:
        _relativize_node_paths(node, base_dir)
    for node in thread.top_comments:
        _relativize_node_paths(node, base_dir)


def validate_threads_url(url: str) -> str:
    """Validate and normalize a Threads post URL."""
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("Thiếu trường 'url'.")
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or parsed.netloc.lower() not in _ALLOWED_THREADS_HOSTS:
        raise ValueError("URL không hợp lệ. Chỉ hỗ trợ đường dẫn từ threads.net hoặc threads.com.")
    return cleaned


class ThreadsService:
    """Synchronous Threads data & media downloader decoupled from the video rendering pipeline."""

    def __init__(
        self,
        *,
        project_root_dir: Path | None = None,
        storage_dir: Path | None = None,
        max_concurrent_scrapes: int = 2,
        scrape_fn: Callable[..., ScrapedThread] | None = None,
    ) -> None:
        self.project_root_dir = (project_root_dir or project_root()).resolve()
        self.storage_dir = (storage_dir or (self.project_root_dir / "storage" / "threads")).resolve()
        self._scrape_fn = scrape_fn
        self._semaphore = threading.Semaphore(max(1, int(max_concurrent_scrapes)))

    def _get_scrape_fn(self) -> Callable[..., ScrapedThread]:
        if self._scrape_fn is not None:
            return self._scrape_fn
        from ..web.v2.scraper import scrape_threads_v2

        return scrape_threads_v2

    def scrape_sync(
        self,
        url: str,
        *,
        comment_mode: str = CommentMode.TOP_LIKES_WITH_AUTHOR.value,
        max_comments: int = 8,
        min_likes: int = DEFAULT_MIN_COMMENT_LIKES,
        scroll_rounds: int = DEFAULT_SCROLL_ROUNDS,
        include_urls: bool = False,
    ) -> dict[str, Any]:
        """Scrape a Threads post synchronously, download all media into `storage/threads/`, and return relative paths."""
        clean_url = validate_threads_url(url)

        mode = (comment_mode or CommentMode.TOP_LIKES_WITH_AUTHOR.value).strip()
        if mode not in _VALID_COMMENT_MODES:
            raise ValueError(
                f"comment_mode không hợp lệ: '{mode}'. Hỗ trợ: {', '.join(sorted(_VALID_COMMENT_MODES))}."
            )

        clamped_comments = max(1, min(50, int(max_comments)))
        clamped_min_likes = max(0, int(min_likes))
        clamped_scroll = max(1, min(20, int(scroll_rounds)))

        run_id = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
        run_dir = self.storage_dir / run_id
        media_dir = run_dir / "media"
        media_dir.mkdir(parents=True, exist_ok=True)

        scrape_fn = self._get_scrape_fn()
        with self._semaphore:
            scraped = scrape_fn(
                clean_url,
                media_cache_dir=media_dir,
                comment_mode=mode,
                max_comments=clamped_comments,
                min_likes=clamped_min_likes,
                scroll_rounds=clamped_scroll,
            )

        _relativize_thread_paths(scraped, self.project_root_dir)
        thread_json_path = run_dir / "thread_tree.json"
        scraped.save_json(thread_json_path)

        thread_payload = scraped.to_dict()
        if not include_urls:
            thread_payload = _strip_url_fields(thread_payload)

        return {
            "storage_dir": "/Users/tranhung/programing/mmo/social_media_poster/" + _to_relative_posix(str(run_dir), self.project_root_dir),
            "thread_json_path": _to_relative_posix(str(thread_json_path), self.project_root_dir),
            "thread": thread_payload,
        }
