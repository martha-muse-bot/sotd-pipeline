"""Download a store's public product feed (Shopify's ``/products.json``)."""

from __future__ import annotations

import json
import re
import subprocess
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from sotd.store_feeds.db import Product

PAGE_SIZE = 250
MAX_PAGES = 100  # Shopify refuses to go past 25,000 products
PAGE_PAUSE = 0.4
RETRY_WAITS = (2, 4)
THROTTLE_WAIT = 60
MAX_THROTTLE_WAITS = 30  # in a row; then leave the store for the next run
LONGEST_WAIT = 900
USER_AGENT = "sotd-store-feeds"


@dataclass(frozen=True)
class FeedResult:
    products: list[Product]
    error: str | None  # None means every page was read


class _PageError(Exception):
    pass


class _PageLimit(_PageError):
    pass


class _Throttled(Exception):
    def __init__(self, wait: float):
        self.wait = wait


class FetchError(Exception):
    """The request got no HTTP answer."""


@dataclass(frozen=True)
class Response:
    status_code: int
    text: str
    retry_after: str = ""


def fetch(url: str, *, run: Callable[..., Any] = subprocess.run) -> Response:
    """GET a page with curl.

    Not a Python HTTP library: Shopify's edge answers those with 429 at almost any speed, over
    HTTP/1.1 and HTTP/2 alike, while curl with the same User-Agent is served normally.
    """
    command = ["curl", "-sSL", "--globoff", "--compressed", "--proto", "=https", "--max-time", "60"]
    command += ["-A", USER_AGENT, "-w", "\n%{http_code} %header{retry-after}", url]
    try:
        result = run(command, capture_output=True, text=True, errors="replace")
    except FileNotFoundError as e:
        raise FetchError("curl is not installed") from e
    if result.returncode != 0:
        raise FetchError(result.stderr.strip() or f"curl exit {result.returncode}")
    text, _, trailer = result.stdout.rpartition("\n")
    status, _, retry_after = trailer.partition(" ")
    return Response(int(status), text, retry_after)


def download(
    host: str,
    *,
    get: Callable[..., Any] = fetch,
    sleep: Callable[[float], object] = time.sleep,
    expired: Callable[[], bool] = lambda: False,
    max_pages: int = MAX_PAGES,
) -> FeedResult:
    """Read a store's whole feed, waiting as long as a throttling store asks.

    Shopify serves only a feed's first 25,000 products. Past that, the store's shaving
    collections are read as well, since each has its own limit.
    """

    def read(path: str, key: str, limit: int = MAX_PAGES) -> Iterator[dict[str, Any]]:
        return _read_pages(f"https://{host}{path}", key, limit, get, sleep, expired)

    products: dict[str, Product] = {}

    def collect(items: Iterable[dict[str, Any]]) -> None:
        for item in items:
            if isinstance(item, dict) and item.get("handle"):
                product = _to_product(item)
                products.setdefault(product.handle, product)

    try:
        collect(read("/products.json", "products", max_pages))
        return FeedResult(list(products.values()), None)
    except _PageLimit as e:
        error = str(e)
    except _PageError as e:
        return FeedResult(list(products.values()), str(e))

    if max_pages == MAX_PAGES:
        error = "over 25000 products; read the newest and the shaving collections"
        try:
            handles = [
                c["handle"]
                for c in read("/collections.json", "collections")
                if isinstance(c, dict)
                and c.get("products_count")
                and re.search("shav|soap", c.get("handle") or "")
            ]
        except _PageError as e:
            return FeedResult(list(products.values()), f"collections, {e}")
        for handle in handles:
            try:
                collect(read(f"/collections/{quote(handle)}/products.json", "products"))
            except _PageError as e:
                error = f"collection {handle}, {e}"
    return FeedResult(list(products.values()), error)


def _read_pages(
    url: str,
    key: str,
    limit: int,
    get: Callable[..., Any],
    sleep: Callable[[float], object],
    expired: Callable[[], bool],
) -> Iterator[dict[str, Any]]:
    """Yield items until an empty page. A short page is not the end: stores hide some products."""
    for page in range(1, limit + 1):
        if page > 1:
            sleep(PAGE_PAUSE)
        try:
            items = _fetch_page(f"{url}?limit={PAGE_SIZE}&page={page}", key, get, sleep, expired)
        except _PageError as e:
            raise _PageError(f"page {page}: {e}") from e
        if not items:
            return
        yield from items
    raise _PageLimit(f"page limit {limit} reached")


def _fetch_page(
    url: str,
    key: str,
    get: Callable[..., Any],
    sleep: Callable[[float], object],
    expired: Callable[[], bool],
) -> list[dict[str, Any]]:
    failures = waits = 0
    while True:
        if expired():
            raise _PageError("time limit reached")
        try:
            return _request_page(url, key, get)
        except _Throttled as e:
            if e.wait > LONGEST_WAIT:
                raise _PageError(f"asked to wait {e.wait} s") from e
            if waits == MAX_THROTTLE_WAITS:
                raise _PageError(f"still throttled after {waits} waits") from e
            waits += 1
            sleep(max(e.wait, 1))
        except _PageError:
            if failures == len(RETRY_WAITS):
                raise
            sleep(RETRY_WAITS[failures])
            failures += 1


def _request_page(url: str, key: str, get: Callable[..., Any]) -> list[dict[str, Any]]:
    try:
        response = get(url)
        if response.status_code == 429:
            wait = response.retry_after
            raise _Throttled(int(wait) if wait.isdigit() else THROTTLE_WAIT)
        if response.status_code != 200:
            raise _PageError(f"HTTP {response.status_code}")
        body = json.loads(response.text)
    except ValueError as e:
        raise _PageError("not a product feed") from e
    except FetchError as e:
        raise _PageError(str(e)) from e
    items = body.get(key) if isinstance(body, dict) else None
    if not isinstance(items, list):
        raise _PageError("not a product feed")
    return items


def _to_product(item: dict[str, Any]) -> Product:
    images = item.get("images") or []
    return Product(
        handle=item["handle"],
        title=item.get("title") or "",
        vendor=item.get("vendor") or "",
        product_type=item.get("product_type") or "",
        created_at=item.get("created_at") or "",
        image_url=(images[0].get("src") or "") if images else "",
    )
