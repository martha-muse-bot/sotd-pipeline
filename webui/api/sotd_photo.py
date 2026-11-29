"""Extract SOTD header photo/link URLs from comment bodies."""

from __future__ import annotations

import re
from typing import Optional

# Prefer markdown links whose parenthetical target is already an http(s) URL.
# This skips broken outer wrappers like **[date](**[**url**](url)**)** from
# My Shave Den, where the inner ](https://...) holds the clean URL.
_MARKDOWN_HTTP_LINK = re.compile(r"\[([^\]]*)\]\(\s*(https?://[^)\s]+)")
_MARKDOWN_ANGLE_LINK = re.compile(r"\[([^\]]*)\]\(\s*<(https?://[^>]+)>")


def extract_sotd_header_link(body: Optional[str]) -> Optional[str]:
    """Return the first markdown link URL on the SOTD header line, or None.

    The header is the first non-empty line of the comment body. Any markdown
    link on that line counts (no image-host inference); only the first URL
    is returned.

    Nested/broken wrappers (e.g. My Shave Den iOS) are handled by matching
    only links whose parenthetical target starts with http(s):// — the
    markdown protocol already keeps that target clean.
    """
    if not body:
        return None

    header = ""
    for line in body.splitlines():
        stripped = line.strip()
        if stripped:
            header = stripped
            break

    if not header:
        return None

    match = _MARKDOWN_HTTP_LINK.search(header)
    if match:
        return match.group(2).strip() or None

    match = _MARKDOWN_ANGLE_LINK.search(header)
    if match:
        return match.group(2).strip() or None

    return None


def prefer_first_photo_url(existing: Optional[str], new: Optional[str]) -> Optional[str]:
    """Keep the first non-null photo URL when merging mismatch items."""
    return existing if existing else new
