"""Playwright-powered Threads post & comment scraper with GraphQL/SSR extraction and spam filtering."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from typing import Any, Callable
import urllib.request

from ..core.models import CommentMode, SegmentItem, ensure_root_first

_SPAM_PATTERNS = re.compile(
    r"(shopee\.vn|shope\.ee|s\.shopee|lazada\.vn|tiktok\.com/@|bio\s+link|link\s+mua|giỏ\s+hàng|aff|pass\s+đồ)",
    re.IGNORECASE,
)


def is_spam_comment(text: str) -> bool:
    t = text.strip()
    if not t:
        return True
    if _SPAM_PATTERNS.search(t):
        return True
    # Pure punctuation, single dot, or "chấm / hóng" noise
    alnum = re.sub(r"[^\wà-ỹÀ-Ỹ]", "", t)
    if len(alnum) < 3 or alnum.lower() in {"cham", "chấm", "hong", "hóng", "up"}:
        return True
    return False


def _ensure_threads_profile():
    """Return (CamoufoxProvider, BrowserProfile) for the dedicated 'threads' profile."""
    from ..services.browser_provider import get_provider, register_provider
    from ..services.camoufox_provider import CamoufoxProvider

    prov = get_provider("camoufox")
    if not isinstance(prov, CamoufoxProvider):
        prov = CamoufoxProvider()
        register_provider(prov)

    for prof in prov.list_profiles():
        if prof.name.strip().lower() == "threads":
            return prov, prof

    prof = prov.create_profile("threads", os_name="macos")
    return prov, prof


def open_threads_login_session(profile_dir: Path | None = None) -> None:
    """Launch Camoufox 'threads' profile visibly so the user can log into Threads."""
    del profile_dir  # Managed via CamoufoxProvider profile 'threads'
    prov, prof = _ensure_threads_profile()

    def _login_task(ctx) -> None:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto("https://www.threads.com/login", wait_until="domcontentloaded")
        try:
            page.wait_for_event("close", timeout=600_000)
        except Exception:
            pass

    try:
        prov.run_in_session(prof.id, _login_task, auto_start=True, headless=False)
    finally:
        try:
            prov.kill_profile(prof.id)
        except Exception:
            pass


def scrape_threads_url(
    url: str,
    *,
    profile_dir: Path | None = None,
    media_cache_dir: Path,
    comment_mode: str = CommentMode.TOP_LIKES_WITH_AUTHOR.value,
    max_comments: int = 6,
    on_progress: Callable[[str, float], None] | None = None,
) -> tuple[str, list[SegmentItem]]:
    """Scrape a Threads post URL via Camoufox 'threads' profile and return (slug, SegmentItems)."""
    del profile_dir  # Managed via CamoufoxProvider profile 'threads'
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

            # Capture initial SSR JSON BEFORE scrolling so the main thread container is indexed first
            _harvest_ssr_scripts()

            for _ in range(3):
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

    from ..services.browser_provider import resolve_browser_headless

    ssr_payloads, xhr_payloads, final_url, dom_fallback = prov.run_in_session(
        prof.id,
        _scrape_task,
        auto_start=True,
        headless=resolve_browser_headless(default=True),
    )

    if on_progress:
        on_progress("Đang xác định bài gốc & lọc bình luận...", 17.0)

    root, replies = resolve_root_and_replies(
        ssr_payloads,
        xhr_payloads,
        final_url=final_url,
        original_url=url,
        dom_fallback=dom_fallback,
    )
    filtered = _select_comments(root, replies, comment_mode=comment_mode, max_comments=max_comments)

    all_items = [root, *filtered]
    if on_progress:
        on_progress(f"Đang tải ảnh bài gốc & {len(filtered)} bình luận...", 22.0)

    segments: list[SegmentItem] = []
    for idx, item in enumerate(all_items):
        seg_id = "root" if idx == 0 else f"cmt_{idx:02d}"
        avatar_local = _download_asset(item.get("avatar_url", ""), media_cache_dir, f"{seg_id}_avatar")
        img_locals: list[str] = []
        for img_i, img_url in enumerate(item.get("image_urls", [])[:10]):
            local_p = _download_asset(img_url, media_cache_dir, f"{seg_id}_img_{img_i}")
            if local_p:
                img_locals.append(local_p)

        segments.append(
            SegmentItem(
                seg_id=seg_id,
                is_root_post=(idx == 0),
                username=item.get("username", "threads_user"),
                avatar_url=item.get("avatar_url", ""),
                avatar_local=avatar_local,
                raw_text=item.get("text", "").strip(),
                spoken_text=item.get("text", "").strip(),
                image_urls=item.get("image_urls", []),
                image_locals=img_locals,
                likes=int(item.get("likes", 0)),
                replies=int(item.get("replies", 0)),
                reposts=int(item.get("reposts", 0)),
            )
        )

    segments = ensure_root_first(segments)
    slug = _make_slug(segments[0].raw_text or segments[0].username or "threads")
    return slug, segments


def parse_manual_script(raw_script: str) -> tuple[str, list[SegmentItem]]:
    """Turn user-entered blocks (separated by blank lines or `---`) into SegmentItems."""
    blocks = [b.strip() for b in re.split(r"\n\s*---+\s*\n|\n\s*\n", raw_script.strip()) if b.strip()]
    if not blocks:
        raise ValueError("Nội dung kịch bản trống.")

    segments: list[SegmentItem] = []
    for idx, blk in enumerate(blocks):
        username = "tac_gia_threads" if idx == 0 else f"nguoi_dung_{idx:02d}"
        likes = max(50, 2400 // (idx + 1))
        text = blk
        # Support optional `@username: content` prefix
        m = re.match(r"^@?([a-zA-Z0-9._]{2,30})\s*\|\s*(\d+)\s*:\s*(.+)$", blk, re.DOTALL)
        if m:
            username, likes_s, text = m.group(1), m.group(2), m.group(3).strip()
            likes = int(likes_s)
        else:
            m2 = re.match(r"^@([a-zA-Z0-9._]{2,30})\s*:\s*(.+)$", blk, re.DOTALL)
            if m2:
                username, text = m2.group(1), m2.group(2).strip()

        segments.append(
            SegmentItem(
                seg_id="root" if idx == 0 else f"cmt_{idx:02d}",
                is_root_post=(idx == 0),
                username=username,
                raw_text=text,
                spoken_text=text,
                likes=likes,
                replies=max(2, likes // 35),
                reposts=max(1, likes // 18),
            )
        )
    return _make_slug(segments[0].raw_text), segments


def sample_video1_script() -> str:
    """Exact viral Vietnamese words thread from Video 1 for instant 1-click benchmarking."""
    return (
        '@yumemikawa | 7800: Có ai thích từ “nức nở” trong tiếng Việt giống mình không. Đối với mình đây là từ mình thích nhất. '
        "Nó rất đặc biệt và mình ko tìm đc bất cứ từ nước ngoài nào cho mình cảm giác giống nó hết\n\n"
        '@threednatam_ | 1100: Từ tiếng Việt mình thích nhất là chữ “thương”. Trong tiếng Anh dù từ nào đi nữa nó cũng không trọn gói được cái tình và cái ý của chữ “thương”.\n\n'
        '@griffin.jinbe.67 | 1000: với t thì là từ “thổn thức”, nó diễn tả cảm xúc dâng trào, gần như nức nở nhưng lại lặng im trong lòng.\n\n'
        '@putimain | 565: tui thích từ dỗi nữa =)))) kiểu chẳng tìm được cái từ nào ở nc bạn mang cái nghĩa nũng nịu nnay\n\n'
        '@motchaucay | 410: tôi lại ấn tượng với từ “lả lơi” 😍 nói chung khả năng biểu đạt của tiếng Việt quá đỉnh, chỉ một từ ngữ nhỏ bé, khi đọc lên đã gợi bao nhiêu hình dung\n\n'
        '@mem_tra_can | 233: của tui là “thanh” tui có cảm giác nó sạch mà nó mát vl :)))'
    )


_IGNORED_SUBTREE_KEYS = {
    "related_threads",
    "recommended_threads",
    "suggested_users",
    "injected",
    "injected_BCR",
}


def _parse_threads_url_identity(url_str: str) -> tuple[str, str]:
    """Extract (username, shortcode) from a Threads post URL if present."""
    clean = (url_str or "").strip()
    if not clean:
        return "", ""
    m = re.search(r"/@([^/?#]+)/post/([A-Za-z0-9_-]+)", clean)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    m_code = re.search(r"/(?:post|t)/([A-Za-z0-9_-]+)", clean)
    if m_code:
        return "", m_code.group(1).strip()
    m_user = re.search(r"/@([A-Za-z0-9._-]+)", clean)
    if m_user:
        return m_user.group(1).strip(), ""
    return "", ""


def _parse_single_post_dict(p: dict[str, Any]) -> dict[str, Any] | None:
    pk = str(p.get("pk") or p.get("id") or "")
    code = str(p.get("code") or "")
    user = p.get("user") or {}
    username = str(user.get("username") or "").strip()
    caption = p.get("caption") or {}
    text = caption.get("text") if isinstance(caption, dict) else ""
    info = p.get("text_post_app_info") or {}
    if not text:
        frags = ((info.get("text_fragments") or {}).get("fragments") or [])
        text = "".join(f.get("plaintext", "") for f in frags if isinstance(f, dict))
    text = (text or "").strip()
    images = _extract_post_images(p)
    if not username or (not text and not images):
        return None

    dedup_key = pk or code or f"{username}:{text[:50]}"
    reply_to_author = info.get("reply_to_author")
    reply_to_username = (
        str(reply_to_author.get("username") or "").strip()
        if isinstance(reply_to_author, dict)
        else ""
    )
    is_reply = bool(info.get("is_reply")) or bool(reply_to_author)

    return {
        "pk": pk,
        "code": code,
        "dedup_key": dedup_key,
        "username": username,
        "avatar_url": user.get("profile_pic_url") or "",
        "text": text,
        "image_urls": images,
        "likes": int(p.get("like_count") or 0),
        "replies": int(info.get("direct_reply_count") or 0),
        "reposts": int((info.get("repost_count") or 0) + (info.get("quote_count") or 0)),
        "is_reply": is_reply,
        "reply_to_username": reply_to_username,
        "from_json": True,
    }


def _collect_post_objects(payloads: list[Any]) -> list[dict[str, Any]]:
    seen_keys: set[str] = set()
    extracted: list[dict[str, Any]] = []

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            if "post" in node and isinstance(node["post"], dict):
                parsed = _parse_single_post_dict(node["post"])
                if parsed and parsed["dedup_key"] not in seen_keys:
                    seen_keys.add(parsed["dedup_key"])
                    extracted.append(parsed)
            elif "user" in node and ("caption" in node or "text_post_app_info" in node):
                parsed = _parse_single_post_dict(node)
                if parsed and parsed["dedup_key"] not in seen_keys:
                    seen_keys.add(parsed["dedup_key"])
                    extracted.append(parsed)
            for k, v in node.items():
                if k in _IGNORED_SUBTREE_KEYS:
                    continue
                _walk(v)
        elif isinstance(node, list):
            for elem in node:
                _walk(elem)

    for payload in payloads:
        _walk(payload)
    return extracted


def resolve_root_and_replies(
    ssr_payloads: list[Any],
    xhr_payloads: list[Any],
    *,
    final_url: str = "",
    original_url: str = "",
    dom_fallback: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Deterministically resolve the true root post (always index 0) and clean reply candidates."""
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
            if parsed.get("image_urls") and not existing.get("image_urls"):
                existing["image_urls"] = parsed["image_urls"]
            return existing
        seen_by_key[key] = parsed
        ordered_posts.append(parsed)
        return parsed

    def _parse_thread_items(items: list[Any]) -> list[dict[str, Any]]:
        group: list[dict[str, Any]] = []
        for elem in items:
            if isinstance(elem, dict) and isinstance(elem.get("post"), dict):
                p = _parse_single_post_dict(elem["post"])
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

            if "post" in node and isinstance(node["post"], dict):
                p = _parse_single_post_dict(node["post"])
                if p is not None:
                    _register(p)
            elif "user" in node and ("caption" in node or "text_post_app_info" in node):
                p = _parse_single_post_dict(node)
                if p is not None:
                    _register(p)

            for k, v in node.items():
                if k in _IGNORED_SUBTREE_KEYS:
                    continue
                _walk(v, parent_key=str(k))
        elif isinstance(node, list):
            for elem in node:
                _walk(elem, parent_key=parent_key)

    # Always walk initial SSR scripts BEFORE asynchronous XHR/GraphQL pagination responses
    for payload in ssr_payloads:
        _walk(payload)
    for payload in xhr_payloads:
        _walk(payload)

    if not ordered_posts and dom_fallback:
        for idx, raw in enumerate(dom_fallback):
            item = dict(raw)
            item.setdefault("dedup_key", f"dom_{idx}_{item.get('username', '')}")
            item.setdefault("is_reply", idx > 0)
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

    root: dict[str, Any] | None = None

    # Priority 1: `containing_thread` matching target shortcode/user (handles both root links & reply share links)
    if containing_groups:
        matched_cg = None
        if url_code:
            matched_cg = next(
                (g for g in containing_groups if any(p.get("code") == url_code for p in g)),
                None,
            )
        if matched_cg is None and url_user:
            matched_cg = next(
                (g for g in containing_groups if any(p.get("username", "").lower() == url_user.lower() for p in g)),
                None,
            )
        target_cg = matched_cg or containing_groups[0]
        root = next((p for p in target_cg if not p.get("is_reply")), target_cg[0])

    # Priority 2: Any `thread_items` group containing `url_code` -> walk up to its non-reply head
    if root is None and url_code:
        for grp in thread_groups:
            if any(p.get("code") == url_code for p in grp):
                if not grp[0].get("is_reply"):
                    root = grp[0]
                    break
                exact = next((p for p in grp if p.get("code") == url_code and not p.get("is_reply")), None)
                if exact is not None:
                    root = exact
                    break

    # Priority 3: Direct shortcode match on a non-reply post
    if root is None and url_code:
        root = next(
            (p for p in ordered_posts if p.get("code") == url_code and not p.get("is_reply")),
            None,
        )

    # Priority 4: URL username match on a non-reply post
    if root is None and url_user:
        root = next(
            (p for p in ordered_posts if p.get("username", "").lower() == url_user.lower() and not p.get("is_reply")),
            None,
        )

    # Priority 5: First non-reply post across thread groups or all posts (prevents comments in early XHR from winning)
    if root is None:
        for grp in thread_groups:
            cand = next((p for p in grp if not p.get("is_reply")), None)
            if cand is not None:
                root = cand
                break
    if root is None:
        root = next((p for p in ordered_posts if not p.get("is_reply")), ordered_posts[0])

    root_key = root.get("dedup_key")
    root_author = root.get("username", "")
    replies: list[dict[str, Any]] = []
    for p in ordered_posts:
        if p.get("dedup_key") == root_key:
            continue
        # Exclude standalone root posts from other unrelated authors (e.g., feed / related threads)
        if p.get("from_json") and not p.get("is_reply") and p.get("username") != root_author:
            continue
        replies.append(p)

    return root, replies


def _extract_post_images(p: dict[str, Any]) -> list[str]:
    urls: list[str] = []
    carousel = p.get("carousel_media") or []
    candidates_containers = carousel if carousel else [p]
    for item in candidates_containers:
        if not isinstance(item, dict):
            continue
        # Skip video thumbnails if video_versions exist? Still useful if post is image meme
        img_v2 = (item.get("image_versions2") or {}).get("candidates") or []
        if img_v2 and isinstance(img_v2[0], dict) and img_v2[0].get("url"):
            if not item.get("video_versions"):
                urls.append(img_v2[0]["url"])
    return urls


def _extract_dom_fallback(page) -> list[dict[str, Any]]:
    try:
        return page.evaluate(
            """() => {
                const results = [];
                const articles = document.querySelectorAll('[data-pressable-container="true"]');
                articles.forEach((el) => {
                    const userLink = el.querySelector('a[href^="/@"]');
                    if (!userLink) return;
                    const username = userLink.getAttribute('href').replace('/@', '').split('/')[0];
                    const avatarImg = el.querySelector('img[alt*="profile"], img');
                    const spans = Array.from(el.querySelectorAll('span[dir="auto"]'))
                        .map(s => s.innerText.trim())
                        .filter(t => t && t !== username && !/^[0-9.,KMB]+$/.test(t) && t.length > 2);
                    const text = spans.join('\\n').trim();
                    if (username && text) {
                        results.push({
                            username,
                            avatar_url: avatarImg ? avatarImg.src : '',
                            text,
                            image_urls: [],
                            likes: 0,
                            replies: 0,
                            reposts: 0
                        });
                    }
                });
                return results;
            }"""
        )
    except Exception:
        return []


def _select_comments(
    root: dict[str, Any],
    replies: list[dict[str, Any]],
    *,
    comment_mode: str,
    max_comments: int,
) -> list[dict[str, Any]]:
    author = root.get("username", "")
    clean: list[dict[str, Any]] = []
    for r in replies:
        txt = r.get("text", "")
        if r.get("username") != author and is_spam_comment(txt):
            continue
        if not txt and not r.get("image_urls"):
            continue
        clean.append(r)

    if comment_mode == CommentMode.AUTHOR_ONLY.value:
        # Keep chronological order for multi-part author storytelling!
        author_items = [r for r in clean if r.get("username") == author]
        return author_items[:max_comments]

    if comment_mode == CommentMode.TOP_LIKES_NO_AUTHOR.value:
        others = [r for r in clean if r.get("username") != author]
        others.sort(key=lambda x: int(x.get("likes", 0)), reverse=True)
        return others[:max_comments]

    # TOP_LIKES_WITH_AUTHOR
    clean.sort(key=lambda x: int(x.get("likes", 0)), reverse=True)
    return clean[:max_comments]


def _download_asset(url: str, cache_dir: Path, prefix: str) -> str:
    if not url or not url.startswith("http"):
        return ""
    ext = ".png" if ".png" in url.lower() else ".jpg"
    digest = hashlib.md5(url.encode("utf-8")).hexdigest()[:10]
    dest = cache_dir / f"{prefix}_{digest}{ext}"
    if dest.exists() and dest.stat().st_size > 100:
        return str(dest)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=12) as resp:
            dest.write_bytes(resp.read())
        return str(dest)
    except Exception:
        return ""


def _make_slug(text: str) -> str:
    words = re.findall(r"[a-zA-Z0-9à-ỹÀ-ỸđĐ]+", text.lower())[:4]
    if not words:
        return "threads_video"
    raw = "_".join(words)
    # Transliterate Vietnamese accents for clean MP4 filenames (like giamsuc.mp4 in Video 2)
    vi_map = str.maketrans(
        "àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ",
        "aaaaaaaaaaaaaaaaaeeeeeeeeeeeiiiiiooooooooooooooooouuuuuuuuuuuyyyyyd",
    )
    slug = re.sub(r"[^a-z0-9_]", "", raw.translate(vi_map))
    return slug[:32] or "threads_video"

