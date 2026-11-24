"""Playwright-powered Threads post & comment scraper with GraphQL/SSR extraction and spam filtering."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from typing import Any
import urllib.request

from ..core.models import CommentMode, SegmentItem

_SPAM_PATTERNS = re.compile(
    r"(shopee\.vn|shope\.ee|s\.shopee|lazada\.vn|tiktok\.com/@|bio\s+link|link\s+mua|giỏ\s+hàng|aff|pass\s+đồ)",
    re.IGNORECASE,
)

_IG_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


def _shortcode_to_pk(shortcode: str) -> str:
    """Decode an Instagram/Threads URL shortcode into its numeric media PK."""
    if not shortcode or len(shortcode) > 16:
        return ""
    val = 0
    for ch in shortcode:
        idx = _IG_ALPHABET.find(ch)
        if idx < 0:
            return ""
        val = val * 64 + idx
    return str(val) if val > 0 else ""


def _parse_threads_url(url: str) -> tuple[str, str]:
    """Extract (username, post_code) from a Threads URL if present."""
    u = (url or "").strip()
    m = re.search(r"/@([A-Za-z0-9._]+)/post/([A-Za-z0-9_-]+)", u)
    if m:
        return m.group(1), m.group(2)
    m2 = re.search(r"/(?:post|t)/([A-Za-z0-9_-]+)", u)
    if m2:
        return "", m2.group(1)
    m3 = re.search(r"/@([A-Za-z0-9._]+)", u)
    if m3:
        return m3.group(1), ""
    return "", ""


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


def open_threads_login_session(profile_dir: Path) -> None:
    """Launch a visible Chromium window with persistent profile so user can log into Threads."""
    from playwright.sync_api import sync_playwright

    profile_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=False,
            viewport={"width": 1100, "height": 820},
            args=["--disable-blink-features=AutomationControlled"],
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto("https://www.threads.com/login", wait_until="domcontentloaded")
        # Wait until the user closes the browser window after signing in
        try:
            page.wait_for_event("close", timeout=600_000)
        except Exception:
            pass
        finally:
            try:
                ctx.close()
            except Exception:
                pass


def scrape_threads_url(
    url: str,
    *,
    profile_dir: Path,
    media_cache_dir: Path,
    comment_mode: str = CommentMode.TOP_LIKES_WITH_AUTHOR.value,
    max_comments: int = 6,
) -> tuple[str, list[SegmentItem]]:
    """Scrape a Threads post URL and return (title_slug, ordered SegmentItems)."""
    from playwright.sync_api import sync_playwright

    media_cache_dir.mkdir(parents=True, exist_ok=True)
    ssr_payloads: list[Any] = []
    graphql_payloads: list[Any] = []
    final_url = url.strip()

    with sync_playwright() as p:
        use_persistent = (profile_dir / "Default").exists() or any(profile_dir.glob("*Cookie*"))
        if use_persistent:
            ctx = p.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir),
                headless=True,
                viewport={"width": 1280, "height": 1600},
                args=["--disable-blink-features=AutomationControlled"],
            )
        else:
            browser = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
            ctx = browser.new_context(
                viewport={"width": 1280, "height": 1600},
                locale="vi-VN",
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),
            )

        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        def _on_response(resp) -> None:
            if "graphql" in resp.url or "api/v1" in resp.url:
                try:
                    data = resp.json()
                    graphql_payloads.append(data)
                except Exception:
                    pass

        page.on("response", _on_response)
        page.goto(url.strip(), wait_until="domcontentloaded", timeout=45_000)
        page.wait_for_timeout(2500)
        final_url = page.url or final_url

        seen_scripts: set[int] = set()

        def _collect_ssr_scripts() -> None:
            scripts_json = page.evaluate(
                """() => Array.from(document.querySelectorAll('script[type="application/json"]'))
                            .map(s => s.textContent).filter(Boolean)"""
            )
            for raw_s in scripts_json:
                h = hash(raw_s)
                if h in seen_scripts:
                    continue
                seen_scripts.add(h)
                if "thread_items" in raw_s or "text_post_app_info" in raw_s:
                    try:
                        ssr_payloads.append(json.loads(raw_s))
                    except Exception:
                        pass

        # Capture SSR JSON & top-of-page DOM BEFORE scrolling so root post is always first
        _collect_ssr_scripts()
        dom_initial = _extract_dom_fallback(page)

        # Scroll 3 times to load additional comment threads
        for _ in range(3):
            page.mouse.wheel(0, 1800)
            page.wait_for_timeout(900)

        _collect_ssr_scripts()
        dom_scrolled = _extract_dom_fallback(page)
        ctx.close()

    # Merge DOM fallback preserving initial top-of-page order
    dom_fallback: list[dict[str, Any]] = []
    seen_dom: set[tuple[str, str]] = set()
    for d_item in [*dom_initial, *dom_scrolled]:
        sig = (d_item.get("username", ""), d_item.get("text", ""))
        if sig not in seen_dom:
            seen_dom.add(sig)
            dom_fallback.append(d_item)

    # SSR payloads MUST precede async GraphQL reply payloads so root post is never pushed behind comments
    posts = _collect_post_objects([*ssr_payloads, *graphql_payloads])
    if not posts and dom_fallback:
        posts = dom_fallback

    if not posts:
        raise RuntimeError("Không đọc được nội dung bài viết Threads. Hãy kiểm tra link hoặc bấm Đăng nhập Threads.")

    in_user, in_code = _parse_threads_url(url)
    fin_user, fin_code = _parse_threads_url(final_url)
    target_username = fin_user or in_user
    target_code = fin_code or in_code
    target_pk = _shortcode_to_pk(target_code)

    root, replies = _pick_root_and_replies(
        posts,
        target_code=target_code,
        target_pk=target_pk,
        target_username=target_username,
    )
    filtered = _select_comments(root, replies, comment_mode=comment_mode, max_comments=max_comments)

    all_items = [root, *filtered]
    segments: list[SegmentItem] = []
    for idx, item in enumerate(all_items):
        seg_id = "root" if idx == 0 else f"cmt_{idx:02d}"
        avatar_local = _download_asset(item.get("avatar_url", ""), media_cache_dir, f"{seg_id}_avatar")
        img_locals: list[str] = []
        for img_i, img_url in enumerate(item.get("image_urls", [])[:2]):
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

    slug = _make_slug(root.get("text", "") or root.get("username", "threads"))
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


def _collect_post_objects(payloads: list[Any]) -> list[dict[str, Any]]:
    seen_keys: set[str] = set()
    extracted: list[dict[str, Any]] = []

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            if "post" in node and isinstance(node["post"], dict):
                _try_parse_post(node["post"])
            elif "user" in node and ("caption" in node or "text_post_app_info" in node):
                _try_parse_post(node)
            for k, v in node.items():
                # Skip embedded quoted/reposted external posts so they don't pollute replies
                if k in ("quoted_post", "reposted_post"):
                    continue
                _walk(v)
        elif isinstance(node, list):
            for elem in node:
                _walk(elem)

    def _try_parse_post(p: dict[str, Any]) -> None:
        raw_pk = str(p.get("pk") or p.get("id") or "")
        pk = raw_pk.split("_")[0] if raw_pk else ""
        code = str(p.get("code") or "")
        user = p.get("user") or {}
        username = user.get("username") or ""
        caption = p.get("caption") or {}
        text = caption.get("text") if isinstance(caption, dict) else ""
        if not text:
            # Try text_fragments
            frags = (((p.get("text_post_app_info") or {}).get("text_fragments") or {}).get("fragments") or [])
            text = "".join(f.get("plaintext", "") for f in frags if isinstance(f, dict))
        text = (text or "").strip()
        images = _extract_post_images(p)
        if not username or (not text and not images):
            return

        sig_key = f"sig:{username}:{text[:80]}:{len(images)}"
        keys_to_check = [k for k in (f"pk:{pk}" if pk else "", f"code:{code}" if code else "", sig_key) if k]
        if any(k in seen_keys for k in keys_to_check):
            return
        seen_keys.update(keys_to_check)

        info = p.get("text_post_app_info") or {}
        is_reply: bool | None = None
        if isinstance(info, dict) and "reply_to_author" in info:
            is_reply = info["reply_to_author"] is not None
        elif "reply_to_post_id" in p:
            is_reply = bool(p.get("reply_to_post_id"))

        extracted.append(
            {
                "pk": pk,
                "code": code,
                "is_reply": is_reply,
                "username": username,
                "avatar_url": user.get("profile_pic_url") or "",
                "text": text,
                "image_urls": images,
                "likes": int(p.get("like_count") or 0),
                "replies": int(info.get("direct_reply_count") or 0) if isinstance(info, dict) else 0,
                "reposts": (
                    int((info.get("repost_count") or 0) + (info.get("quote_count") or 0))
                    if isinstance(info, dict)
                    else 0
                ),
            }
        )

    for payload in payloads:
        _walk(payload)
    return extracted


def _pick_root_and_replies(
    posts: list[dict[str, Any]],
    *,
    target_code: str = "",
    target_pk: str = "",
    target_username: str = "",
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Pinpoint the exact linked main post as root (#1) and separate genuine replies."""
    root_idx = -1
    uname_lower = target_username.lower()

    # 1. Exact URL shortcode or decoded media PK match
    if target_code or target_pk:
        for i, p in enumerate(posts):
            if (target_code and p.get("code") == target_code) or (
                target_pk and p.get("pk") == target_pk
            ):
                root_idx = i
                break

    # 2. Match URL @username + non-reply, non-affiliate post
    if root_idx < 0 and uname_lower:
        candidates = [
            i for i, p in enumerate(posts)
            if (p.get("username") or "").lower() == uname_lower
        ]
        non_reply = [
            i for i in candidates
            if posts[i].get("is_reply") is False and not _SPAM_PATTERNS.search(posts[i].get("text", ""))
        ]
        if non_reply:
            root_idx = non_reply[0]
        else:
            non_spam = [i for i in candidates if not _SPAM_PATTERNS.search(posts[i].get("text", ""))]
            if non_spam:
                root_idx = non_spam[0]
            elif candidates:
                root_idx = candidates[0]

    # 3. First explicit top-level (non-reply) post in SSR order
    if root_idx < 0:
        for i, p in enumerate(posts):
            if p.get("is_reply") is False:
                root_idx = i
                break

    # 4. Fallback to first SSR post
    if root_idx < 0:
        root_idx = 0

    root = posts[root_idx]
    root_pk = root.get("pk") or ""
    root_code = root.get("code") or ""
    root_sig = (root.get("username", ""), root.get("text", "").strip())

    replies: list[dict[str, Any]] = []
    for i, p in enumerate(posts):
        if i == root_idx:
            continue
        if root_pk and p.get("pk") == root_pk:
            continue
        if root_code and p.get("code") == root_code:
            continue
        if (p.get("username", ""), p.get("text", "").strip()) == root_sig:
            continue
        replies.append(p)

    # Exclude unrelated standalone suggested threads when reply metadata is present
    if any(r.get("is_reply") is True for r in replies):
        replies = [r for r in replies if r.get("is_reply") is not False]

    return root, replies


def _extract_post_images(p: dict[str, Any]) -> list[str]:
    urls: list[str] = []
    carousel = p.get("carousel_media") or []
    candidates_containers = carousel if carousel else [p]
    for item in candidates_containers:
        if not isinstance(item, dict):
            continue
        # Extract both native images and video/reel preview thumbnails so post never loses its photo
        img_v2 = (item.get("image_versions2") or {}).get("candidates") or []
        if img_v2 and isinstance(img_v2[0], dict) and img_v2[0].get("url"):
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
                    const postImgs = Array.from(el.querySelectorAll('img')).filter(img => {
                        const s = img.src || '';
                        const alt = (img.alt || '').toLowerCase();
                        return s.startsWith('http') && !alt.includes('profile') && !alt.includes('avatar') && img !== avatarImg;
                    }).map(img => img.src);
                    const spans = Array.from(el.querySelectorAll('span[dir="auto"]'))
                        .map(s => s.innerText.trim())
                        .filter(t => t && t !== username && !/^[0-9.,KMB]+$/.test(t) && t.length > 2);
                    const text = spans.join('\\n').trim();
                    if (username && (text || postImgs.length > 0)) {
                        results.push({
                            username,
                            avatar_url: avatarImg ? avatarImg.src : '',
                            text: text || '😴',
                            image_urls: postImgs,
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
        if _SPAM_PATTERNS.search(txt):
            continue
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
    dest = (cache_dir / f"{prefix}_{digest}{ext}").resolve()
    if dest.exists() and dest.stat().st_size > 100:
        return str(dest)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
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

