"""Tests for downloading a store's product feed."""

import json
import subprocess

import pytest

from sotd.store_feeds.client import FetchError, Response, download, fetch


def no_sleep(_seconds):
    pass


def page_of(url):
    return int(url.rpartition("page=")[2])


def product(n, **extra):
    return {"handle": f"p{n}", "title": f"Soap {n}", "vendor": "V", "product_type": "Soap"} | extra


def pages(*sizes, failures=None, error=None):
    """A store serving pages of the given sizes; ``failures`` maps page -> failed attempts."""
    remaining = dict(failures or {})

    def get(url):
        page = page_of(url)
        if remaining.get(page, 0) > 0:
            remaining[page] -= 1
            if error is not None:
                raise error
            return Response(500, "")
        start = sum(sizes[: page - 1])
        size = sizes[page - 1] if page <= len(sizes) else 0
        items = [product(n) for n in range(start, start + size)]
        return Response(200, json.dumps({"products": items}))

    return get


def serve(*products):
    def get(url):
        return Response(200, json.dumps({"products": products if page_of(url) == 1 else []}))

    return get


def test_short_page_does_not_end_download():
    r = download("a.com", get=pages(250, 12, 30, 0), sleep=no_sleep)
    assert (len(r.products), r.error) == (292, None)


def test_failed_page_is_retried():
    r = download("a.com", get=pages(250, 40, 0, failures={2: 2}), sleep=no_sleep)
    assert (len(r.products), r.error) == (290, None)


def test_persistent_failure_keeps_products_and_reports_error():
    r = download("a.com", get=pages(250, failures={2: 99}), sleep=no_sleep)
    assert len(r.products) == 250
    assert r.error == "page 2: HTTP 500"


def test_timeout_is_retried_then_reported():
    flaky = pages(5, 0, failures={1: 2}, error=FetchError("timed out"))
    assert download("a.com", get=flaky, sleep=no_sleep).error is None
    dead = pages(5, 0, failures={1: 99}, error=FetchError("timed out"))
    assert download("a.com", get=dead, sleep=no_sleep).error == "page 1: timed out"


def huge_store(url):
    """A store past Shopify's 25,000-product limit, with two shaving collections."""
    path, _, query = url.removeprefix("https://a.com").partition("?")
    page = int(query.rpartition("page=")[2])
    if path == "/products.json":
        return Response(200, json.dumps({"products": [product(page)]}))
    if path == "/collections.json":
        handles = {"wet-shaving": 2, "bar-soap": 1, "empty-soaps": 0, "shoes": 9}
        rows = [{"handle": h, "products_count": n} for h, n in handles.items()]
        return Response(200, json.dumps({"collections": rows if page == 1 else []}))
    items = {
        "/collections/wet-shaving/products.json": [product(1), product(501)],
        "/collections/bar-soap/products.json": [product(502)],
    }[path]
    return Response(200, json.dumps({"products": items if page == 1 else []}))


def test_store_past_the_limit_also_reads_its_shaving_collections():
    r = download("a.com", get=huge_store, sleep=no_sleep)
    handles = [p.handle for p in r.products]
    assert handles[100:] == [product(501)["handle"], product(502)["handle"]]
    # Still incomplete: a product missing here may only be past the limit, not gone
    assert r.error == "over 25000 products; read the newest and the shaving collections"


def test_failed_collection_keeps_everything_read_so_far():
    def get(url):
        return Response(500, "") if "wet-shaving" in url else huge_store(url)

    r = download("a.com", get=get, sleep=no_sleep)
    assert len(r.products) == 101  # the other collection is still read
    assert r.error == "collection wet-shaving, page 1: HTTP 500"


def test_probe_with_a_page_limit_does_not_read_collections():
    r = download("a.com", get=huge_store, sleep=no_sleep, max_pages=1)
    assert (len(r.products), r.error) == (1, "page limit 1 reached")


def test_html_page_is_not_a_feed():
    def get(url):
        return Response(200, "<html>hello</html>")

    r = download("a.com", get=get, sleep=no_sleep)
    assert (r.products, r.error) == ([], "page 1: not a product feed")


def test_product_shifting_between_pages_is_kept_once():
    def get(url):
        shown = {1: [product(1), product(2)], 2: [product(2), product(3)]}.get(page_of(url), [])
        return Response(200, json.dumps({"products": shown}))

    r = download("a.com", get=get, sleep=no_sleep)
    assert [p.handle for p in r.products] == ["p1", "p2", "p3"]


def test_image_and_missing_fields():
    with_image = product(1, images=[{"src": "https://img.example/1.jpg"}], created_at="2026-11-16")
    bare = {"handle": "p2", "title": "Bare", "vendor": None}
    r = download("a.com", get=serve(with_image, bare), sleep=no_sleep)
    assert [(p.image_url, p.created_at) for p in r.products] == [
        ("https://img.example/1.jpg", "2026-11-16"),
        ("", ""),
    ]
    assert r.products[1].vendor == ""


def throttled(times, retry_after):
    """A one-product store that answers 429 to the first ``times`` requests."""
    left = [times]

    def get(url):
        if left[0] > 0:
            left[0] -= 1
            return Response(429, "local_rate_limited", retry_after)
        items = [product(1)] if page_of(url) == 1 else []
        return Response(200, json.dumps({"products": items}))

    return get


def test_throttled_store_waits_as_told_and_continues():
    waits = []
    r = download("a.com", get=throttled(10, "75"), sleep=waits.append)
    assert (len(r.products), r.error) == (1, None)
    assert waits[:10] == [75] * 10


def test_throttled_without_usable_header_waits_a_minute():
    for header in ("", "Wed, 21 Oct 2026 07:28:00 GMT"):
        waits = []
        assert download("a.com", get=throttled(1, header), sleep=waits.append).error is None
        assert waits[0] == 60


def test_stops_when_time_is_up_even_while_throttled():
    waits = []
    r = download(
        "a.com",
        get=throttled(10**6, ""),
        sleep=waits.append,
        expired=lambda: len(waits) >= 3,
    )
    assert (r.products, r.error) == ([], "page 1: time limit reached")


def curl(stdout="", returncode=0, stderr="", commands=None):
    def run(cmd, **_kwargs):
        if commands is not None:
            commands.append(cmd)
        return subprocess.CompletedProcess(cmd, returncode, stdout, stderr)

    return run


def test_fetch_reads_body_status_and_retry_after():
    commands = []
    run = curl("first\nsecond\n429 60", commands=commands)
    assert fetch("https://a.com/x", run=run) == Response(429, "first\nsecond", "60")
    assert commands[0][0] == "curl" and commands[0][-1] == "https://a.com/x"
    assert fetch("https://a.com/x", run=curl("ok\n200 ")) == Response(200, "ok", "")


def test_fetch_failure_is_reported():
    with pytest.raises(FetchError, match="Could not resolve host"):
        fetch("https://a.com", run=curl("", 6, "curl: (6) Could not resolve host: a.com"))


def test_fetch_without_curl_says_so():
    def run(cmd, **_kwargs):
        raise FileNotFoundError("curl")

    with pytest.raises(FetchError, match="curl is not installed"):
        fetch("https://a.com", run=run)


def test_store_that_never_stops_throttling_is_given_up():
    waits = []
    r = download("a.com", get=lambda url: Response(429, "", "60"), sleep=waits.append)
    assert r.error == "page 1: still throttled after 30 waits"
    assert len(waits) == 30


def test_zero_retry_after_still_pauses():
    waits = []
    download("a.com", get=lambda url: Response(429, "", "0"), sleep=waits.append)
    assert min(waits) >= 1


def test_very_long_retry_after_skips_the_store_instead_of_waiting():
    waits = []
    r = download("a.com", get=lambda url: Response(429, "", "86400"), sleep=waits.append)
    assert (r.error, waits) == ("page 1: asked to wait 86400 s", [])


def test_malformed_product_is_skipped():
    def get(url):
        items = [{"title": "no handle"}, None, product(1)] if page_of(url) == 1 else []
        return Response(200, json.dumps({"products": items}))

    r = download("a.com", get=get, sleep=no_sleep)
    assert ([p.handle for p in r.products], r.error) == (["p1"], None)


def test_malformed_collection_is_skipped():
    def get(url):
        if "/collections.json" in url and page_of(url) == 1:
            rows = [{"products_count": 3}, {"handle": "soap", "products_count": 1}]
            return Response(200, json.dumps({"collections": rows}))
        if "/collections/soap/" in url:
            return Response(200, json.dumps({"products": [product(999)] * (page_of(url) == 1)}))
        return huge_store(url)

    assert "p999" in [p.handle for p in download("a.com", get=get, sleep=no_sleep).products]


def test_fetch_does_not_expand_braces_in_urls():
    commands = []
    fetch("https://a.com/{x,y}", run=curl("ok\n200 ", commands=commands))
    assert "--globoff" in commands[0]


def counting(get):
    """``get`` plus the list of URLs it was asked for."""
    urls = []

    def counted(url):
        urls.append(url)
        return get(url)

    return counted, urls


def known(*numbers):
    return {f"p{n}" for n in numbers}


def test_stops_at_the_first_page_with_nothing_new():
    get, urls = counting(pages(3, 3, 3, 0))
    r = download("a.com", get=get, sleep=no_sleep, known=known(*range(1, 9)))
    assert [page_of(u) for u in urls] == [1, 2]  # p0 is new; page 2 has nothing new
    assert (len(r.products), r.error, r.newest_only, r.read_to_end) == (6, None, True, False)


def test_reads_to_the_end_while_pages_have_new_products():
    r = download("a.com", get=pages(3, 3, 0), sleep=no_sleep, known=known(0, 1, 3, 4))
    assert (len(r.products), r.error, r.newest_only, r.read_to_end) == (6, None, False, True)


def test_nothing_known_reads_everything():
    r = download("a.com", get=pages(3, 3, 0), sleep=no_sleep)
    assert (len(r.products), r.read_to_end) == (6, True)


def test_page_without_usable_products_does_not_stop_the_download():
    def get(url):
        items = {1: [None], 2: [product(1)]}.get(page_of(url), [])
        return Response(200, json.dumps({"products": items}))

    r = download("a.com", get=get, sleep=no_sleep, known=known(5))
    assert [p.handle for p in r.products] == ["p1"]


def test_very_large_store_with_nothing_new_skips_its_collections():
    get, urls = counting(huge_store)
    r = download("a.com", get=get, sleep=no_sleep, known=known(1))
    assert (len(urls), r.error, r.newest_only) == (1, None, True)


def test_read_to_end_of_a_very_large_store_needs_every_collection():
    assert download("a.com", get=huge_store, sleep=no_sleep).read_to_end is True

    def get(url):
        return Response(500, "") if "wet-shaving" in url else huge_store(url)

    assert download("a.com", get=get, sleep=no_sleep).read_to_end is False


def test_failed_download_is_not_read_to_end():
    r = download("a.com", get=pages(3, failures={2: 99}), sleep=no_sleep, known=known(1))
    assert (r.error, r.read_to_end, r.newest_only) == ("page 2: HTTP 500", False, False)
