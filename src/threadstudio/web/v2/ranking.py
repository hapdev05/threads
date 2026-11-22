"""Pure ranking & filtering rules for Web Threads V2.

Rules:
  - Part I: Root post.
  - Part II: All comments by the root author (original order preserved, no likes threshold).
  - Part III: Non-author comments with likes >= 10 (and not spam), sorted by likes descending.
  - Replies attached to each comment remain in their original nested `children` list (never flattened).
  - `max_comments` is an absolute cap on (Part II + Part III) combined.
"""
from __future__ import annotations

import re

from ...core.models import CommentMode
from .models import ThreadNode

MIN_COMMENT_LIKES = 10

_SPAM_PATTERNS = re.compile(
    r"(shopee\.vn|shope\.ee|s\.shopee|lazada\.vn|tiktok\.com/@|bio\s+link|link\s+mua|giỏ\s+hàng|aff|pass\s+đồ)",
    re.IGNORECASE,
)


def is_spam_text(text: str) -> bool:
    """Return True for affiliate spam or meaningless noise like 'chấm', 'hóng', 'up'."""
    t = (text or "").strip()
    if not t:
        return True
    if _SPAM_PATTERNS.search(t):
        return True
    alnum = re.sub(r"[^\wà-ỹÀ-Ỹ]", "", t)
    if len(alnum) < 3 or alnum.lower() in {"cham", "chấm", "hong", "hóng", "up"}:
        return True
    return False


def _has_content(node: ThreadNode) -> bool:
    return bool((node.raw_text or "").strip()) or bool(node.media)


def rank_and_select_comments(
    root: ThreadNode,
    raw_comments: list[ThreadNode],
    *,
    comment_mode: str = CommentMode.TOP_LIKES_WITH_AUTHOR.value,
    max_comments: int = 8,
    min_likes: int = MIN_COMMENT_LIKES,
) -> tuple[list[ThreadNode], list[ThreadNode]]:
    """Partition comments into Part II (author) & Part III (top likes >= min_likes), apply comment_mode filter, and cap total.

    Returns:
        (author_comments, top_comments) where len(author_comments) + len(top_comments) <= max_comments.
    """
    author_username = (root.username or "").strip().lower()
    cap = max(0, int(max_comments))

    part_ii_author: list[ThreadNode] = []
    part_iii_others: list[ThreadNode] = []

    for cmt in raw_comments:
        if not _has_content(cmt):
            continue
        is_author = bool(author_username) and (cmt.username or "").strip().lower() == author_username
        cmt.is_author = is_author

        # Keep visible replies in original order; mark author replies cleanly
        clean_replies: list[ThreadNode] = []
        for rep in cmt.children:
            if not _has_content(rep):
                continue
            rep.is_author = bool(author_username) and (rep.username or "").strip().lower() == author_username
            rep.role = "reply"
            clean_replies.append(rep)
        cmt.children = clean_replies

        reply_to_u = (cmt.reply_to_username or "").strip().lower()
        is_direct_author_comment = (
            is_author
            and int(cmt.reply_level or 0) <= 1
            and (not reply_to_u or reply_to_u == author_username)
        )

        if is_direct_author_comment:
            cmt.role = "author_comment"
            part_ii_author.append(cmt)
        else:
            # Non-author comments (or author replies that weren't linked to a parent) must not be
            # promoted as Part II author continuations.
            if is_author:
                continue
            # Non-author comments must have likes >= min_likes and not be spam (unless carrying media)
            if int(cmt.likes) < int(min_likes):
                continue
            if is_spam_text(cmt.raw_text) and not cmt.media:
                continue
            cmt.role = "comment"
            part_iii_others.append(cmt)

    # Part II keeps original chronological/appearance order; Part III sorted strictly by likes desc
    part_iii_others.sort(key=lambda c: int(c.likes), reverse=True)

    if cap == 0:
        return [], []

    if comment_mode == CommentMode.AUTHOR_ONLY.value:
        selected_author = part_ii_author[:cap]
        selected_top: list[ThreadNode] = []
    elif comment_mode == CommentMode.TOP_LIKES_NO_AUTHOR.value:
        selected_author = []
        selected_top = part_iii_others[:cap]
    else:
        selected_author = part_ii_author[:cap]
        remaining = max(0, cap - len(selected_author))
        selected_top = part_iii_others[:remaining]

    # Assign clean deterministic node_ids after selection
    idx = 1
    for cmt in (*selected_author, *selected_top):
        cmt.node_id = f"cmt_{idx:02d}"
        for r_idx, rep in enumerate(cmt.children, start=1):
            rep.node_id = f"{cmt.node_id}_r{r_idx:02d}"
        idx += 1

    return selected_author, selected_top
