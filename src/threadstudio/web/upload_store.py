"""Video upload storage and output directory browser with path-traversal protection."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re
import uuid

from ..core.config import project_root

ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}
ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def _sanitize_filename(name: str) -> str:
    base = Path(name).name.strip() or "video.mp4"
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base)
    return cleaned[:120] or "video.mp4"


@dataclass
class StoredVideo:
    source_type: str  # "upload" | "output"
    source_id: str
    filename: str
    size_bytes: int
    modified_at: str
    path: Path

    def to_dict(self) -> dict:
        return {
            "source_type": self.source_type,
            "source_id": self.source_id,
            "filename": self.filename,
            "size_bytes": self.size_bytes,
            "modified_at": self.modified_at,
            "preview_url": f"/api/media/preview?source_type={self.source_type}&source_id={self.source_id}",
        }


class UploadStore:
    """Manages uploaded videos in user_data/web_uploads and rendered videos in output/."""

    def __init__(
        self,
        upload_dir: Path | None = None,
        output_dir: Path | None = None,
        thumbnail_dir: Path | None = None,
    ) -> None:
        self.upload_dir = (upload_dir or (project_root() / "user_data" / "web_uploads")).resolve()
        self.output_dir = (output_dir or (project_root() / "output")).resolve()
        self.thumbnail_dir = (thumbnail_dir or (project_root() / "user_data" / "web_thumbnails")).resolve()
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.thumbnail_dir.mkdir(parents=True, exist_ok=True)

    def allocate_thumbnail_target(self, original_filename: str) -> tuple[str, Path, str]:
        """Allocate a unique directory for an incoming thumbnail image."""
        safe_name = _sanitize_filename(original_filename or "thumbnail.jpg")
        ext = Path(safe_name).suffix.lower()
        if ext not in ALLOWED_IMAGE_EXTENSIONS:
            raise ValueError(f"Định dạng ảnh thumbnail không hỗ trợ: {ext or '(không có đuôi file)'}")
        thumb_id = uuid.uuid4().hex[:16]
        target_dir = self.thumbnail_dir / thumb_id
        target_dir.mkdir(parents=True, exist_ok=True)
        return thumb_id, target_dir / safe_name, safe_name

    def resolve_thumbnail(self, thumb_id: str) -> Path:
        """Resolve a stored thumbnail path safely by thumbnail_id."""
        if not re.fullmatch(r"[a-f0-9]{8,32}", thumb_id or ""):
            raise FileNotFoundError("thumbnail_id không hợp lệ.")
        folder = (self.thumbnail_dir / thumb_id).resolve()
        if not folder.is_relative_to(self.thumbnail_dir) or not folder.is_dir():
            raise FileNotFoundError("Không tìm thấy ảnh thumbnail.")
        files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in ALLOWED_IMAGE_EXTENSIONS]
        if not files:
            raise FileNotFoundError("Thư mục thumbnail trống.")
        return files[0]

    def allocate_upload_target(self, original_filename: str) -> tuple[str, Path, str]:
        """Allocate a unique directory for an incoming upload stream."""
        safe_name = _sanitize_filename(original_filename)
        ext = Path(safe_name).suffix.lower()
        if ext not in ALLOWED_VIDEO_EXTENSIONS:
            raise ValueError(f"Định dạng video không hỗ trợ: {ext or '(không có đuôi file)'}")
        upload_id = uuid.uuid4().hex[:16]
        target_dir = self.upload_dir / upload_id
        target_dir.mkdir(parents=True, exist_ok=True)
        return upload_id, target_dir / safe_name, safe_name

    def resolve_source(self, source_type: str, source_id: str) -> StoredVideo:
        """Resolve a video path safely from either 'upload' or 'output'."""
        if source_type == "upload":
            if not re.fullmatch(r"[a-f0-9]{8,32}", source_id or ""):
                raise FileNotFoundError("upload_id không hợp lệ.")
            folder = (self.upload_dir / source_id).resolve()
            if not folder.is_relative_to(self.upload_dir) or not folder.is_dir():
                raise FileNotFoundError("Không tìm thấy video đã upload.")
            files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in ALLOWED_VIDEO_EXTENSIONS]
            if not files:
                raise FileNotFoundError("Thư mục upload trống.")
            target = files[0]
            stat = target.stat()
            return StoredVideo(
                source_type="upload",
                source_id=source_id,
                filename=target.name,
                size_bytes=stat.st_size,
                modified_at=datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
                path=target,
            )

        if source_type == "output":
            candidate = (self.output_dir / source_id).resolve()
            if not candidate.is_relative_to(self.output_dir) or not candidate.is_file():
                raise FileNotFoundError("Không tìm thấy video trong thư mục output.")
            if candidate.suffix.lower() not in ALLOWED_VIDEO_EXTENSIONS:
                raise ValueError("File được chọn không phải định dạng video hợp lệ.")
            stat = candidate.stat()
            rel = candidate.relative_to(self.output_dir).as_posix()
            return StoredVideo(
                source_type="output",
                source_id=rel,
                filename=candidate.name,
                size_bytes=stat.st_size,
                modified_at=datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
                path=candidate,
            )

        raise ValueError(f"source_type không hợp lệ: {source_type}")

    def list_output_videos(self, limit: int = 40) -> list[StoredVideo]:
        """List rendered videos in output/ sorted newest first."""
        if not self.output_dir.exists():
            return []
        found: list[tuple[float, Path]] = []
        for path in self.output_dir.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in ALLOWED_VIDEO_EXTENSIONS:
                continue
            # Skip intermediate clip/b-roll folders inside job output directories
            if any(part in ("clips", "video-phu", "media-cache") for part in path.parts):
                continue
            try:
                found.append((path.stat().st_mtime, path))
            except OSError:
                continue

        found.sort(key=lambda item: item[0], reverse=True)
        results: list[StoredVideo] = []
        for mtime, path in found[:limit]:
            rel = path.relative_to(self.output_dir).as_posix()
            results.append(
                StoredVideo(
                    source_type="output",
                    source_id=rel,
                    filename=path.name,
                    size_bytes=path.stat().st_size,
                    modified_at=datetime.fromtimestamp(mtime).isoformat(timespec="seconds"),
                    path=path,
                )
            )
        return results
