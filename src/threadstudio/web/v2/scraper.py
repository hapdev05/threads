"""Web Threads V2 Scraper — preserves comment order, nested visible replies, and downloads image/video/audio."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from typing import Any, Callable
import urllib.request

from ...core.ffmpeg_utils import probe_duration_safe
from ...scrapers.threads_scraper import (
    _IGNORED_SUBTREE_KEYS,
    _ensure_threads_profile,
    _extract_dom_fallback,
    _make_slug,
    _parse_threads_url_identity,
)
from .models import MediaAsset, ScrapedThread, ThreadNode
from .ranking import MIN_COMMENT_LIKES, rank_and_select_comments

_V2_IGNORED_SUBTREE_KEYS = _IGNORED_SUBTREE_KEYS | {
    "relatedPosts",
    "related_posts",
    "carousel_media",
    "quoted_post",
    "reposted_post",
}
DEFAULT_SCROLL_ROUNDS = 7


def _extract_media_assets(p: dict[str, Any]) -> list[MediaAsset]:
    """Extract all image, video, and audio attachments from a Threads post JSON dict."""
    assets: list[MediaAsset] = []
    seen_urls: set[str] = set()

    def _add(kind: str, url: str, *, width: int = 0, height: int = 0, duration_sec: float = 0.0) -> None:
        clean = (url or "").strip()
        if not clean or clean in seen_urls:
            return
        seen_urls.add(clean)
        assets.append(
            MediaAsset(
                kind=kind,  # type: ignore[arg-type]
                url=clean,
                width=int(width or 0),
                height=int(height or 0),
                duration_sec=float(duration_sec or 0.0),
            )
        )

    carousel = p.get("carousel_media") or []
    containers = carousel if isinstance(carousel, list) and carousel else [p]

    for item in containers:
        if not isinstance(item, dict):
            continue
        vid_versions = item.get("video_versions") or []
        if isinstance(vid_versions, list) and vid_versions:
            best_vid = next(
                (v for v in vid_versions if isinstance(v, dict) and v.get("url")),
                None,
            )
            if best_vid is not None:
                _add(
                    "video",
                    str(best_vid.get("url") or ""),
                    width=int(best_vid.get("width") or item.get("original_width") or 0),
                    height=int(best_vid.get("height") or item.get("original_height") or 0),
                    duration_sec=float(item.get("video_duration") or p.get("video_duration") or 0.0),
                )
            continue

        img_v2 = (item.get("image_versions2") or {}).get("candidates") or []
        if isinstance(img_v2, list) and img_v2 and isinstance(img_v2[0], dict) and img_v2[0].get("url"):
            _add(
                "image",
                str(img_v2[0]["url"]),
                width=int(img_v2[0].get("width") or item.get("original_width") or 0),
                height=int(img_v2[0].get("height") or item.get("original_height") or 0),
            )

    # Voice note / audio attachment
    info = p.get("text_post_app_info") or {}
    audio_objs = [p.get("audio"), info.get("audio"), info.get("voice_note")]
    for a_obj in audio_objs:
        if not isinstance(a_obj, dict):
            continue
        a_url = (
            a_obj.get("audio_src")
            or a_obj.get("progressive_download_url")
            or a_obj.get("url")
            or ""
        )
        if a_url:
            dur_ms = float(a_obj.get("duration_in_ms") or a_obj.get("duration_ms") or 0.0)
            dur_s = float(a_obj.get("duration") or (dur_ms / 1000.0 if dur_ms > 0 else 0.0))
            _add("audio", str(a_url), duration_sec=dur_s)

    return assets


def _parse_post_dict_v2(p: dict[str, Any]) -> dict[str, Any] | None:
    pk = str(p.get("pk") or p.get("id") or "")
    code = str(p.get("code") or "")
    user = p.get("user") or {}
    username = str(user.get("username") or "").strip()
    caption = p.get("caption") or {}
    text = caption.get("text") if isinstance(caption, dict) else ""
    info = p.get("text_post_app_info") or {}
    if not text:
        frags = (info.get("text_fragments") or {}).get("fragments") or []
        text = "".join(f.get("plaintext", "") for f in frags if isinstance(f, dict))
    text = (text or "").strip()
    media = _extract_media_assets(p)
    if not username or (not text and not media):
        return None

    dedup_key = pk or code or f"{username}:{text[:50]}"
    reply_to_author = info.get("reply_to_author")
    reply_to_username = (
        str(reply_to_author.get("username") or "").strip()
        if isinstance(reply_to_author, dict)
        else ""
    )
    reply_to_post_id = str(
        info.get("reply_to_post_id")
        or info.get("direct_reply_to_post_id")
        or ""
    ).strip()
    try:
        reply_level = int(info.get("reply_level") or 0)
    except Exception:
        reply_level = 0
    is_reply = bool(info.get("is_reply")) or bool(reply_to_author) or bool(reply_to_post_id) or reply_level >= 1

    return {
        "pk": pk,
        "code": code,
        "dedup_key": dedup_key,
        "username": username,
        "avatar_url": str(user.get("profile_pic_url") or ""),
        "text": text,
        "media": media,
        "likes": int(p.get("like_count") or 0),
        "replies": int(info.get("direct_reply_count") or 0),
        "reposts": int((info.get("repost_count") or 0) + (info.get("quote_count") or 0)),
        "is_reply": is_reply,
        "reply_to_post_id": reply_to_post_id,
        "reply_to_username": reply_to_username,
        "reply_level": reply_level,
        "from_json": True,
    }


def _dict_to_node(raw: dict[str, Any], *, node_id: str, role: str, is_author: bool = False) -> ThreadNode:
    media_list = [
        m if isinstance(m, MediaAsset) else MediaAsset.from_dict(m)
        for m in (raw.get("media") or [])
    ]
    return ThreadNode(
        node_id=node_id,
        role=role,  # type: ignore[arg-type]
        username=str(raw.get("username") or "threads_user"),
        is_author=is_author,
        avatar_url=str(raw.get("avatar_url") or ""),
        raw_text=str(raw.get("text") or "").strip(),
        spoken_text=str(raw.get("text") or "").strip(),
        likes=int(raw.get("likes") or 0),
        replies_count=int(raw.get("replies") or 0),
        reposts=int(raw.get("reposts") or 0),
        media=media_list,
        dedup_key=str(raw.get("dedup_key") or ""),
        reply_to_post_id=str(raw.get("reply_to_post_id") or ""),
        reply_to_username=str(raw.get("reply_to_username") or ""),
        reply_level=int(raw.get("reply_level") or 0),
    )


def resolve_thread_tree(
    ssr_payloads: list[Any],
    xhr_payloads: list[Any],
    *,
    final_url: str = "",
    original_url: str = "",
    dom_fallback: list[dict[str, Any]] | None = None,
) -> tuple[ThreadNode, list[ThreadNode]]:
    """Resolve the root post and ordered comment trees (each comment keeps its visible replies)."""
    seen_by_key: dict[str, dict[str, Any]] = {}
    ordered_posts: list[dict[str, Any]] = []
    containing_groups: list[list[dict[str, Any]]] = []
    thread_groups: list[list[dict[str, Any]]] = []

    def _register(parsed: dict[str, Any]) -> dict[str, Any]:
        key = parsed["dedup_key"]
        existing = seen_by_key.get(key)
        if existing is not None:
            if parsed.get("code") and not existing.get("code"):
                existing["code"] = parsed["code"]
            if int(parsed.get("likes", 0)) > int(existing.get("likes", 0)):
                existing["likes"] = parsed["likes"]
            if parsed.get("media") and not existing.get("media"):
                existing["media"] = parsed["media"]
            if parsed.get("reply_to_post_id") and not existing.get("reply_to_post_id"):
                existing["reply_to_post_id"] = parsed["reply_to_post_id"]
            if parsed.get("reply_to_username") and not existing.get("reply_to_username"):
                existing["reply_to_username"] = parsed["reply_to_username"]
            if int(parsed.get("reply_level", 0)) > int(existing.get("reply_level", 0)):
                existing["reply_level"] = parsed["reply_level"]
            return existing
        seen_by_key[key] = parsed
        ordered_posts.append(parsed)
        return parsed

    def _parse_thread_items(items: list[Any]) -> list[dict[str, Any]]:
        group: list[dict[str, Any]] = []
        for elem in items:
            if isinstance(elem, dict) and isinstance(elem.get("post"), dict):
                p = _parse_post_dict_v2(elem["post"])
                if p is not None:
                    group.append(_register(p))
        return group

    def _parse_posts_edges(edges: list[Any]) -> list[dict[str, Any]]:
        """Parse modern Threads `direct_replies.edges[*].node.posts.edges[*].node` groups."""
        group: list[dict[str, Any]] = []
        for edge in edges:
            if not isinstance(edge, dict):
                continue
            cand = edge.get("node")
            if isinstance(cand, dict) and ("user" in cand or "caption" in cand or "text_post_app_info" in cand):
                p = _parse_post_dict_v2(cand)
                if p is not None:
                    group.append(_register(p))
        return group

    def _walk(node: Any, *, parent_key: str = "") -> None:
        if isinstance(node, dict):
            if isinstance(node.get("thread_items"), list):
                group = _parse_thread_items(node["thread_items"])
                if group:
                    thread_groups.append(group)
                    if parent_key in ("containing_thread", "main_thread"):
                        containing_groups.append(group)

            # Modern Threads GraphQL: `direct_replies.edges[*].node.posts.edges[*].node`
            posts_obj = node.get("posts")
            if isinstance(posts_obj, dict) and isinstance(posts_obj.get("edges"), list):
                group = _parse_posts_edges(posts_obj["edges"])
                if group:
                    thread_groups.append(group)

            if "post" in node and isinstance(node["post"], dict):
                p = _parse_post_dict_v2(node["post"])
                if p is not None:
                    _register(p)
            elif "user" in node and isinstance(node.get("text_post_app_info"), dict):
                p = _parse_post_dict_v2(node)
                if p is not None:
                    _register(p)
            for k, v in node.items():
                if k in _V2_IGNORED_SUBTREE_KEYS:
                    continue
                _walk(v, parent_key=str(k))
        elif isinstance(node, list):
            for elem in node:
                _walk(elem, parent_key=parent_key)

    for payload in ssr_payloads:
        _walk(payload)
    for payload in xhr_payloads:
        _walk(payload)

    if not ordered_posts and dom_fallback:
        for idx, raw in enumerate(dom_fallback):
            item = dict(raw)
            item.setdefault("dedup_key", f"dom_{idx}_{item.get('username', '')}")
            item.setdefault("is_reply", idx > 0)
            item.setdefault("media", [])
            item["from_json"] = False
            ordered_posts.append(item)

    if not ordered_posts:
        raise RuntimeError(
            "Không đọc được nội dung bài viết Threads. Hãy kiểm tra link hoặc bấm Đăng nhập Threads."
        )

    url_user, url_code = _parse_threads_url_identity(final_url)
    if not url_code and not url_user:
        url_user, url_code = _parse_threads_url_identity(original_url)
    elif not url_code:
        _, orig_code = _parse_threads_url_identity(original_url)
        url_code = orig_code

    root_dict: dict[str, Any] | None = None
    root_group: list[dict[str, Any]] | None = None

    if containing_groups:
        matched_cg = None
        if url_code:
            matched_cg = next((g for g in containing_groups if any(p.get("code") == url_code for p in g)), None)
        if matched_cg is None and url_user:
            matched_cg = next(
                (g for g in containing_groups if any(p.get("username", "").lower() == url_user.lower() for p in g)),
                None,
            )
        root_group = matched_cg or containing_groups[0]
        root_dict = next((p for p in root_group if not p.get("is_reply")), root_group[0])

    if root_dict is None and url_code:
        for grp in thread_groups:
            if any(p.get("code") == url_code for p in grp):
                if not grp[0].get("is_reply"):
                    root_dict = grp[0]
                    root_group = grp
                    break
                exact = next((p for p in grp if p.get("code") == url_code and not p.get("is_reply")), None)
                if exact is not None:
                    root_dict = exact
                    root_group = grp
                    break

    if root_dict is None and url_code:
        root_dict = next((p for p in ordered_posts if p.get("code") == url_code and not p.get("is_reply")), None)
    if root_dict is None and url_user:
        root_dict = next(
            (p for p in ordered_posts if p.get("username", "").lower() == url_user.lower() and not p.get("is_reply")),
            None,
        )
    if root_dict is None:
        for grp in thread_groups:
            cand = next((p for p in grp if not p.get("is_reply")), None)
            if cand is not None:
                root_dict = cand
                root_group = grp
                break
    if root_dict is None:
        root_dict = next((p for p in ordered_posts if not p.get("is_reply")), ordered_posts[0])

    root_key = root_dict["dedup_key"]
    root_pk = str(root_dict.get("pk") or root_key)
    root_author = (root_dict.get("username") or "").strip().lower()
    root_node = _dict_to_node(root_dict, node_id="root", role="root", is_author=True)

    # Build ordered top-level comments while preserving visible replies inside each comment's `children`
    comments_by_key: dict[str, ThreadNode] = {}
    top_parent_by_pk: dict[str, ThreadNode] = {}
    ordered_comments: list[ThreadNode] = []
    used_as_reply: set[str] = set()

    def _is_nested_reply(raw_p: dict[str, Any]) -> bool:
        rt_id = str(raw_p.get("reply_to_post_id") or "").strip()
        r_lvl = int(raw_p.get("reply_level") or 0)
        if r_lvl >= 2:
            return True
        if rt_id and rt_id != root_pk and rt_id != root_key:
            return True
        return False

    def _add_top_comment(raw_p: dict[str, Any]) -> ThreadNode | None:
        k = raw_p["dedup_key"]
        if k == root_key or k in used_as_reply:
            return None
        if raw_p.get("from_json") and not raw_p.get("is_reply") and (raw_p.get("username") or "").strip().lower() != root_author:
            return None
        existing = comments_by_key.get(k)
        if existing is not None:
            return existing
        is_auth = (raw_p.get("username") or "").strip().lower() == root_author
        node = _dict_to_node(
            raw_p,
            node_id=f"raw_cmt_{len(ordered_comments) + 1:02d}",
            role="author_comment" if is_auth else "comment",
            is_author=is_auth,
        )
        comments_by_key[k] = node
        pk_s = str(raw_p.get("pk") or "").strip()
        if pk_s:
            top_parent_by_pk[pk_s] = node
        top_parent_by_pk[k] = node
        ordered_comments.append(node)
        return node

    def _attach_reply(parent: ThreadNode, raw_r: dict[str, Any]) -> None:
        rk = raw_r["dedup_key"]
        if rk == root_key or rk == parent.dedup_key:
            return
        if any(c.dedup_key == rk for c in parent.children):
            return
        is_auth = (raw_r.get("username") or "").strip().lower() == root_author
        rep = _dict_to_node(
            raw_r,
            node_id=f"{parent.node_id}_r{len(parent.children) + 1:02d}",
            role="reply",
            is_author=is_auth,
        )
        parent.children.append(rep)
        used_as_reply.add(rk)
        pk_s = str(raw_r.get("pk") or "").strip()
        if pk_s:
            top_parent_by_pk[pk_s] = parent
        top_parent_by_pk[rk] = parent

    # 1. Author continuation items inside root's own containing_thread become top-level author comments
    if root_group:
        for item in root_group:
            if item["dedup_key"] == root_key:
                continue
            if not _is_nested_reply(item):
                _add_top_comment(item)

    # 2. Each non-root thread group (from `thread_items` or `direct_replies.edges[*].node.posts.edges`)
    #    represents [top_comment, visible_reply_1, visible_reply_2, ...] in screen order
    for grp in thread_groups:
        if not grp:
            continue
        if any(p["dedup_key"] == root_key for p in grp):
            for p in grp:
                if p["dedup_key"] != root_key and not _is_nested_reply(p):
                    _add_top_comment(p)
            continue

        head = grp[0]
        if _is_nested_reply(head):
            rt_id = str(head.get("reply_to_post_id") or "").strip()
            parent = top_parent_by_pk.get(rt_id)
            if parent is not None:
                for sub in grp:
                    _attach_reply(parent, sub)
            continue

        parent = _add_top_comment(head)
        if parent is None:
            continue
        for sub in grp[1:]:
            _attach_reply(parent, sub)

    # 3. Fallback: link any remaining posts — nested replies attach to parent by `reply_to_post_id`
    pending_nested: list[dict[str, Any]] = []
    for p in ordered_posts:
        k = p["dedup_key"]
        if k == root_key or k in comments_by_key or k in used_as_reply:
            continue
        if _is_nested_reply(p):
            pending_nested.append(p)
        else:
            _add_top_comment(p)

    for p in pending_nested:
        k = p["dedup_key"]
        if k in used_as_reply or k in comments_by_key:
            continue
        rt_id = str(p.get("reply_to_post_id") or "").strip()
        parent = top_parent_by_pk.get(rt_id)
        if parent is not None:
            _attach_reply(parent, p)

    return root_node, ordered_comments


def _guess_extension(url: str, kind: str) -> str:
    low = (url or "").lower().split("?", 1)[0]
    for ext in (".mp4", ".mov", ".webm", ".m4a", ".mp3", ".aac", ".ogg", ".wav", ".png", ".webp", ".jpg", ".jpeg"):
        if low.endswith(ext):
            return ext
    if kind == "video":
        return ".mp4"
    if kind == "audio":
        return ".m4a"
    return ".jpg"


def _download_binary(url: str, cache_dir: Path, prefix: str, *, kind: str) -> str:
    if not url or not url.startswith("http"):
        return ""
    ext = _guess_extension(url, kind)
    digest = hashlib.md5(url.encode("utf-8")).hexdigest()[:10]
    dest = cache_dir / f"{prefix}_{digest}{ext}"
    if dest.exists() and dest.stat().st_size > 100:
        return str(dest)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=25) as resp:
            dest.write_bytes(resp.read())
        return str(dest)
    except Exception:
        return ""


def _download_node_assets(node: ThreadNode, cache_dir: Path) -> None:
    if node.avatar_url and not node.avatar_local:
        node.avatar_local = _download_binary(node.avatar_url, cache_dir, f"{node.node_id}_avatar", kind="image")

    for idx, asset in enumerate(node.media):
        if asset.local_path and Path(asset.local_path).is_file():
            local_p = asset.local_path
        else:
            local_p = _download_binary(asset.url, cache_dir, f"{node.node_id}_{asset.kind}_{idx}", kind=asset.kind)
            asset.local_path = local_p

        if local_p and asset.kind in ("video", "audio") and asset.duration_sec <= 0.0:
            asset.duration_sec = probe_duration_safe(Path(local_p))


def scrape_threads_v2(
    url: str,
    *,
    media_cache_dir: Path,
    comment_mode: str = "top_likes_with_author",
    max_comments: int = 8,
    min_likes: int = MIN_COMMENT_LIKES,
    scroll_rounds: int = DEFAULT_SCROLL_ROUNDS,
    on_progress: Callable[[str, float], None] | None = None,
) -> ScrapedThread:
    """Scrape a Threads post URL into a 3-part tree (Root, Author Comments, Top Comments) with full media."""
    media_cache_dir.mkdir(parents=True, exist_ok=True)
    prov, prof = _ensure_threads_profile()

    if on_progress:
        on_progress("Đang mở trang bài viết Threads...", 10.0)

    def _scrape_task(ctx) -> tuple[list[Any], list[Any], str, list[dict[str, Any]]]:
        ssr_payloads: list[Any] = []
        xhr_payloads: list[Any] = []
        seen_raw_scripts: set[str] = set()
        page = ctx.new_page()
        try:
            def _on_response(resp) -> None:
                if "graphql" in resp.url or "api/v1" in resp.url:
                    try:
                        xhr_payloads.append(resp.json())
                    except Exception:
                        pass

            def _harvest_ssr_scripts() -> None:
                scripts_json = page.evaluate(
                    """() => Array.from(document.querySelectorAll('script[type="application/json"]'))
                                .map(s => s.textContent).filter(Boolean)"""
                )
                for raw_s in scripts_json:
                    if raw_s in seen_raw_scripts:
                        continue
                    if "thread_items" in raw_s or "text_post_app_info" in raw_s:
                        seen_raw_scripts.add(raw_s)
                        try:
                            ssr_payloads.append(json.loads(raw_s))
                        except Exception:
                            pass

            page.on("response", _on_response)
            page.goto(url.strip(), wait_until="domcontentloaded", timeout=45_000)
            page.wait_for_timeout(2500)
            final_url = page.url or url.strip()

            _harvest_ssr_scripts()
            for _ in range(max(1, int(scroll_rounds))):
                page.mouse.wheel(0, 1800)
                page.wait_for_timeout(900)
            _harvest_ssr_scripts()

            dom_fallback = _extract_dom_fallback(page)
            return ssr_payloads, xhr_payloads, final_url, dom_fallback
        finally:
            try:
                page.close()
            except Exception:
                pass

    from ...services.browser_provider import resolve_browser_headless

    ssr_payloads, xhr_payloads, final_url, dom_fallback = prov.run_in_session(
        prof.id,
        _scrape_task,
        auto_start=True,
        headless=resolve_browser_headless(default=True),
    )

    if on_progress:
        on_progress("Đang dựng cây bài gốc, bình luận & phản hồi...", 16.0)

    root, raw_comments = resolve_thread_tree(
        ssr_payloads,
        xhr_payloads,
        final_url=final_url,
        original_url=url,
        dom_fallback=dom_fallback,
    )
    author_comments, top_comments = rank_and_select_comments(
        root,
        raw_comments,
        comment_mode=comment_mode,
        max_comments=max_comments,
        min_likes=min_likes,
    )

    slug = _make_slug(root.raw_text or root.username or "threads")
    scraped = ScrapedThread(
        slug=slug,
        source_url=url.strip(),
        root=root,
        author_comments=author_comments,
        top_comments=top_comments,
    )

    if on_progress:
        total_cmts = len(author_comments) + len(top_comments)
        total_reps = sum(len(c.children) for c in (*author_comments, *top_comments))
        on_progress(f"Đang tải ảnh/video/audio cho bài gốc, {total_cmts} bình luận & {total_reps} phản hồi...", 21.0)

    for node in scraped.iter_all_nodes():
        _download_node_assets(node, media_cache_dir)

    return scraped
