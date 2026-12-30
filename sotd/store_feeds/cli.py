"""Look up soaps in the store feed index.

python -m sotd.store_feeds match --month 2026-12 [--proposals] [--json] [--optional]
python -m sotd.store_feeds search "eufros argos"
python -m sotd.store_feeds add-hosts --month 2026-12
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from sotd.store_feeds.client import download
from sotd.store_feeds.db import FeedIndex, Listing
from sotd.store_feeds.hosts import HOSTS_FILE, add_hosts, load_hosts
from sotd.store_feeds.matching import Match, Matcher, link_status, normalize
from sotd.store_feeds.run import latest_path
from sotd.utils.data_dir import get_data_dir

SEARCH_LIMIT = 40
PROBE_SECONDS = 60
# Public DNS names only: no IP addresses, single-label names or shell and curl syntax
_HOSTNAME = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}")


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    data_dir = get_data_dir(args.data_dir)
    try:
        if args.command == "add-hosts":
            return _add_hosts(data_dir, args.month)
        # Read the month first: a missing month is the caller's mistake, not a missing index
        soaps = _load_soaps(data_dir, args) if args.command == "match" else None
    except FileNotFoundError as e:
        print(f"File not found: {e.filename}", file=sys.stderr)
        return 1
    try:
        path = latest_path(data_dir)
        if not path.is_file():
            raise FileNotFoundError("there is none here")
        with FeedIndex(path) as index:
            listings = list(index.listings())
    except (OSError, sqlite3.Error) as e:
        print(f"Store index not available: {e}", file=sys.stderr)
        if not getattr(args, "optional", False):
            return 1
        if args.json:
            print(json.dumps({"available": False, "matches": []}))
        return 0
    if soaps is None:
        _search(listings, args.text)
    else:
        _match(listings, *soaps, as_json=args.json)
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m sotd.store_feeds", description="Look up soaps in store product feeds"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    match = commands.add_parser("match", help="Find store listings for a month's new soaps")
    match.add_argument("--month", required=True, help="YYYY-MM")
    match.add_argument("--proposals", action="store_true", help="Check proposed/ not matched/")
    match.add_argument("--json", action="store_true", help="Print JSON")
    match.add_argument("--optional", action="store_true", help="Succeed when there is no index")
    search = commands.add_parser("search", help="Find listings containing every word")
    search.add_argument("text")
    hosts = commands.add_parser("add-hosts", help="Add stores found in a month's proposals")
    hosts.add_argument("--month", required=True, help="YYYY-MM")
    for command in (match, search, hosts):
        command.add_argument("--data-dir", default="data", help="Data directory")
    return parser


def _load_soaps(
    data_dir: Path, args: argparse.Namespace
) -> tuple[list[tuple[str, str]], list[str]]:
    """The month's (brand, scent) pairs to check, and the strings that cannot be checked."""
    if args.proposals:
        soaps = [(p["brand"], p.get("model") or "") for p in _proposals(data_dir, args.month)]
        return list(dict.fromkeys(soaps)), []
    records = json.loads((data_dir / "matched" / f"{args.month}.json").read_text())["data"]
    soaps, not_checked = [], []
    for soap in filter(None, (record.get("soap") for record in records)):
        matched = soap.get("matched")
        if matched:
            if soap.get("match_type") not in ("brand", "dash_split"):
                continue
            brand, scent = matched.get("brand"), matched.get("scent")
        else:
            brand, _, scent = (soap.get("normalized") or soap["original"]).partition(" - ")
        if brand and scent and not soap.get("overridden"):
            soaps.append((brand.strip(), scent.strip()))
        else:
            not_checked.append(soap["original"])
    return list(dict.fromkeys(soaps)), list(dict.fromkeys(not_checked))


def _proposals(data_dir: Path, month: str) -> list[dict[str, Any]]:
    """The month's proposed soaps, without proposals that only add a pattern."""
    proposals = json.loads((data_dir / "proposed" / f"{month}.json").read_text())["proposals"]
    return [p for p in proposals if p["field"] == "soap" and p["type"] != "new_pattern"]


def _match(
    listings: list[Listing],
    soaps: list[tuple[str, str]],
    not_checked: list[str],
    *,
    as_json: bool,
) -> None:
    matcher = Matcher(listings)
    best = {soap: found[0] for soap in soaps if (found := matcher.find(*soap))}
    with ThreadPoolExecutor(8) as pool:
        links = dict(zip(best, pool.map(link_status, (m.listing.url for m in best.values()))))
    matches = [_describe(soap, match, links[soap]) for soap, match in best.items()]
    not_found = [{"brand": b, "scent": s} for b, s in soaps if (b, s) not in best]
    if as_json:
        report = {
            "available": True,
            "matches": matches,
            "not_found": not_found,
            "not_checked": not_checked,
        }
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return
    for m in matches:
        kind = "" if m["is_shave_soap"] else "  [not clearly a shaving soap]"
        kind += "" if m["is_exact_scent"] else "  [may be another scent]"
        print(
            f"{m['brand']} - {m['scent']}{kind}\n  {m['title']}\n  {m['url']}  (link {m['link']})"
        )
        print(f"  listed {m['created_at'][:10]}, last seen {m['last_seen'][:10]}")
        if m["image_url"]:
            print(f"  {m['image_url']}")
    print(f"\n{len(matches)} of {len(soaps)} soaps found")
    for soap in not_found:
        print(f"  not found    {soap['brand']} - {soap['scent']}")
    for original in not_checked:
        print(f"  not checked  {original}")


def _describe(soap: tuple[str, str], match: Match, link: str) -> dict[str, Any]:
    listing, product = match.listing, match.listing.product
    return {
        "brand": soap[0],
        "scent": soap[1],
        "title": product.title,
        "url": listing.url,
        "image_url": product.image_url,
        "created_at": product.created_at,
        "first_seen": listing.first_seen,
        "last_seen": listing.last_seen,
        "gone": listing.gone,
        "is_shave_soap": match.is_shave_soap,
        "is_exact_scent": match.is_exact_scent,
        "link": link,
    }


def _search(listings: list[Listing], text: str) -> None:
    words = set(normalize(text).split())
    found = [
        row
        for row in listings
        if words <= set(normalize(f"{row.product.vendor} {row.product.title}").split())
    ]
    for row in found[:SEARCH_LIMIT]:
        gone = f"  [gone, last seen {row.last_seen[:10]}]" if row.gone else ""
        print(f"{row.product.title}{gone}\n  {row.url}")
    more = f", showing {SEARCH_LIMIT}" if len(found) > SEARCH_LIMIT else ""
    print(f"{len(found)} listings{more}")


def _add_hosts(data_dir: Path, month: str) -> int:
    urls = (p.get("source_url") or "" for p in _proposals(data_dir, month))
    hosts = {(urlsplit(url).hostname or "").removeprefix("www.") for url in urls}
    new = sorted(set(filter(_HOSTNAME.fullmatch, hosts)) - set(load_hosts(HOSTS_FILE)))
    deadline = time.monotonic() + PROBE_SECONDS

    def has_feed(host: str) -> bool:
        probe = download(host, max_pages=1, expired=lambda: time.monotonic() > deadline)
        return bool(probe.products)

    with ThreadPoolExecutor(8) as pool:
        feeds = [host for host, ok in zip(new, pool.map(has_feed, new)) if ok]
    for host in add_hosts(feeds, HOSTS_FILE):
        print(f"added {host}")
    print(f"{len(feeds)} of {len(new)} new stores have a product feed")
    return 0
