"""Data models for Web Threads V2 (recursive ThreadNode tree & flat TimelineScript)."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any, Iterator, Literal

MediaKind = Literal["image", "video", "audio"]
NodeRole = Literal["root", "author_comment", "comment", "reply"]
TimelineItemKind = Literal["image", "video", "audio"]

_MEDIA_ORDER: dict[str, int] = {"image": 0, "video": 1, "audio": 2}


@dataclass
class MediaAsset:
    """Single media attachment (image, video, or audio) belonging to a post/comment/reply."""

    kind: MediaKind
    url: str = ""
    local_path: str = ""
    duration_sec: float = 0.0
    width: int = 0
    height: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "url": self.url,
            "local_path": self.local_path,
            "duration_sec": round(float(self.duration_sec), 3),
            "width": int(self.width),
            "height": int(self.height),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MediaAsset:
        kind = str(data.get("kind") or "image")
        if kind not in ("image", "video", "audio"):
            kind = "image"
        return cls(
            kind=kind,  # type: ignore[arg-type]
            url=str(data.get("url") or ""),
            local_path=str(data.get("local_path") or ""),
            duration_sec=float(data.get("duration_sec") or 0.0),
            width=int(data.get("width") or 0),
            height=int(data.get("height") or 0),
        )


@dataclass
class TextChunk:
    """One rendered page/chunk of a ThreadNode (used when long text is split along sentences)."""

    chunk_id: str
    raw_text: str
    spoken_text: str = ""
    card_png_path: str = ""
    card_w: int = 0
    card_h: int = 0
    audio_path: str = ""
    audio_duration_sec: float = 0.0

    def __post_init__(self) -> None:
        if not self.spoken_text:
            self.spoken_text = self.raw_text

    def to_dict(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "raw_text": self.raw_text,
            "spoken_text": self.spoken_text,
            "card_png_path": self.card_png_path,
            "card_w": int(self.card_w),
            "card_h": int(self.card_h),
            "audio_path": self.audio_path,
            "audio_duration_sec": round(float(self.audio_duration_sec), 3),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TextChunk:
        return cls(
            chunk_id=str(data.get("chunk_id") or ""),
            raw_text=str(data.get("raw_text") or ""),
            spoken_text=str(data.get("spoken_text") or ""),
            card_png_path=str(data.get("card_png_path") or ""),
            card_w=int(data.get("card_w") or 0),
            card_h=int(data.get("card_h") or 0),
            audio_path=str(data.get("audio_path") or ""),
            audio_duration_sec=float(data.get("audio_duration_sec") or 0.0),
        )


@dataclass
class ThreadNode:
    """Recursive node representing a Threads Root Post, Author Comment, Comment, or Reply."""

    node_id: str
    role: NodeRole
    username: str
    is_author: bool = False
    avatar_url: str = ""
    avatar_local: str = ""
    raw_text: str = ""
    spoken_text: str = ""
    likes: int = 0
    replies_count: int = 0
    reposts: int = 0
    media: list[MediaAsset] = field(default_factory=list)
    children: list[ThreadNode] = field(default_factory=list)
    chunks: list[TextChunk] = field(default_factory=list)
    enabled: bool = True
    dedup_key: str = ""
    reply_to_post_id: str = ""
    reply_to_username: str = ""
    reply_level: int = 0

    def __post_init__(self) -> None:
        if not self.spoken_text:
            self.spoken_text = self.raw_text

    def ordered_media(self) -> list[MediaAsset]:
        """Return media strictly ordered: images -> videos -> audios (preserving relative order)."""
        return sorted(self.media, key=lambda m: _MEDIA_ORDER.get(m.kind, 99))

    def iter_subtree(self) -> Iterator[ThreadNode]:
        """Yield this node followed by all descendants in depth-first pre-order."""
        yield self
        for child in self.children:
            yield from child.iter_subtree()

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "role": self.role,
            "username": self.username,
            "is_author": bool(self.is_author),
            "avatar_url": self.avatar_url,
            "avatar_local": self.avatar_local,
            "raw_text": self.raw_text,
            "spoken_text": self.spoken_text,
            "likes": int(self.likes),
            "replies_count": int(self.replies_count),
            "reposts": int(self.reposts),
            "media": [m.to_dict() for m in self.media],
            "children": [c.to_dict() for c in self.children],
            "chunks": [ch.to_dict() for ch in self.chunks],
            "enabled": bool(self.enabled),
            "dedup_key": self.dedup_key,
            "reply_to_post_id": self.reply_to_post_id,
            "reply_to_username": self.reply_to_username,
            "reply_level": int(self.reply_level),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ThreadNode:
        role = str(data.get("role") or "comment")
        if role not in ("root", "author_comment", "comment", "reply"):
            role = "comment"
        return cls(
            node_id=str(data.get("node_id") or ""),
            role=role,  # type: ignore[arg-type]
            username=str(data.get("username") or "threads_user"),
            is_author=bool(data.get("is_author", False)),
            avatar_url=str(data.get("avatar_url") or ""),
            avatar_local=str(data.get("avatar_local") or ""),
            raw_text=str(data.get("raw_text") or ""),
            spoken_text=str(data.get("spoken_text") or ""),
            likes=int(data.get("likes") or 0),
            replies_count=int(data.get("replies_count") or 0),
            reposts=int(data.get("reposts") or 0),
            media=[MediaAsset.from_dict(m) for m in (data.get("media") or []) if isinstance(m, dict)],
            children=[cls.from_dict(c) for c in (data.get("children") or []) if isinstance(c, dict)],
            chunks=[TextChunk.from_dict(ch) for ch in (data.get("chunks") or []) if isinstance(ch, dict)],
            enabled=bool(data.get("enabled", True)),
            dedup_key=str(data.get("dedup_key") or ""),
            reply_to_post_id=str(data.get("reply_to_post_id") or ""),
            reply_to_username=str(data.get("reply_to_username") or ""),
            reply_level=int(data.get("reply_level") or 0),
        )


@dataclass
class ScrapedThread:
    """Three-part structured Threads scrape result: I (root), II (author_comments), III (top_comments)."""

    slug: str
    source_url: str
    root: ThreadNode
    author_comments: list[ThreadNode] = field(default_factory=list)
    top_comments: list[ThreadNode] = field(default_factory=list)

    def selected_comments(self) -> list[ThreadNode]:
        """Ordered comments: Part II (author comments, original order) then Part III (top likes)."""
        return [*self.author_comments, *self.top_comments]

    def iter_all_nodes(self) -> Iterator[ThreadNode]:
        yield from self.root.iter_subtree()
        for cmt in self.selected_comments():
            yield from cmt.iter_subtree()

    def to_dict(self) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "source_url": self.source_url,
            "root": self.root.to_dict(),
            "author_comments": [c.to_dict() for c in self.author_comments],
            "top_comments": [c.to_dict() for c in self.top_comments],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ScrapedThread:
        return cls(
            slug=str(data.get("slug") or "threads_video"),
            source_url=str(data.get("source_url") or ""),
            root=ThreadNode.from_dict(data.get("root") or {}),
            author_comments=[
                ThreadNode.from_dict(c) for c in (data.get("author_comments") or []) if isinstance(c, dict)
            ],
            top_comments=[
                ThreadNode.from_dict(c) for c in (data.get("top_comments") or []) if isinstance(c, dict)
            ],
        )

    def save_json(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(path.suffix + ".tmp")
        tmp_path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_path.replace(path)

    @classmethod
    def load_json(cls, path: Path) -> ScrapedThread:
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))


@dataclass
class TimelineItem:
    """Single standalone entry in the flat timeline script.

    Array order defines z-layering for visual items (later items overlay earlier items).
    Renderer trims strictly at `duration`, looping source media when `loop` is True.
    """

    kind: TimelineItemKind
    src: str
    start_time: float
    duration: float
    loop: bool = False
    volume: float = 0.0
    x: int | None = None
    y: int | None = None
    width: int | None = None
    height: int | None = None
    fit: str = "contain"
    radius_px: int = 0
    tag: str = ""

    @property
    def end_time(self) -> float:
        return self.start_time + self.duration

    def to_dict(self) -> dict[str, Any]:
        base: dict[str, Any] = {
            "kind": self.kind,
            "src": self.src,
            "start_time": round(float(self.start_time), 3),
            "duration": round(float(self.duration), 3),
            "loop": bool(self.loop),
            "volume": round(float(self.volume), 3),
        }
        if self.kind in ("image", "video"):
            base["x"] = int(self.x or 0)
            base["y"] = int(self.y or 0)
            base["width"] = int(self.width or 0)
            base["height"] = int(self.height or 0)
            base["fit"] = str(self.fit or "contain")
            if int(self.radius_px or 0) > 0:
                base["radius_px"] = int(self.radius_px)
        if self.tag:
            base["tag"] = self.tag
        return base

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TimelineItem:
        kind = str(data.get("kind") or "image")
        if kind not in ("image", "video", "audio"):
            kind = "image"
        is_visual = kind in ("image", "video")
        return cls(
            kind=kind,  # type: ignore[arg-type]
            src=str(data.get("src") or ""),
            start_time=float(data.get("start_time") or 0.0),
            duration=float(data.get("duration") or 0.0),
            loop=bool(data.get("loop", False)),
            volume=float(data.get("volume") or 0.0),
            x=int(data["x"]) if is_visual and "x" in data and data["x"] is not None else None,
            y=int(data["y"]) if is_visual and "y" in data and data["y"] is not None else None,
            width=int(data["width"]) if is_visual and "width" in data and data["width"] is not None else None,
            height=int(data["height"]) if is_visual and "height" in data and data["height"] is not None else None,
            fit=str(data.get("fit") or "contain"),
            radius_px=int(data.get("radius_px") or 0) if is_visual else 0,
            tag=str(data.get("tag") or ""),
        )


@dataclass
class TimelineScript:
    """Declarative flat-array timeline consumed directly by the FFmpeg timeline renderer."""

    version: int = 2
    canvas_width: int = 1080
    canvas_height: int = 1920
    fps: int = 30
    total_duration: float = 0.0
    items: list[TimelineItem] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": int(self.version),
            "canvas": {
                "width": int(self.canvas_width),
                "height": int(self.canvas_height),
                "fps": int(self.fps),
            },
            "total_duration": round(float(self.total_duration), 3),
            "items": [it.to_dict() for it in self.items],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TimelineScript:
        canvas = data.get("canvas") or {}
        return cls(
            version=int(data.get("version") or 2),
            canvas_width=int(canvas.get("width") or 1080),
            canvas_height=int(canvas.get("height") or 1920),
            fps=int(canvas.get("fps") or 30),
            total_duration=float(data.get("total_duration") or 0.0),
            items=[TimelineItem.from_dict(it) for it in (data.get("items") or []) if isinstance(it, dict)],
        )

    def save_json(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(path.suffix + ".tmp")
        tmp_path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_path.replace(path)

    @classmethod
    def load_json(cls, path: Path) -> TimelineScript:
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))
