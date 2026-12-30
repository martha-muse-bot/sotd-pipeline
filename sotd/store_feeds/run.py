"""The ``stores`` step: update the local index of store product feeds."""

from __future__ import annotations

import argparse
import time
import zlib
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sotd.store_feeds.client import FeedResult
from sotd.store_feeds.client import download as download_feed
from sotd.store_feeds.db import FeedIndex, is_intact, publish
from sotd.store_feeds.hosts import load_hosts
from sotd.utils.data_dir import get_data_dir

MAX_AGE = timedelta(hours=24)
TIME_LIMIT = timedelta(hours=6)
FULL_READ_DAYS = 7
NEVER = datetime.min.replace(tzinfo=timezone.utc)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def work_path(data_dir: Path) -> Path:
    return data_dir / "store_feeds" / "work.db"


def latest_path(data_dir: Path) -> Path:
    return data_dir / "store_feeds" / "latest.db"


def finished_at(path: Path) -> datetime | None:
    """When the index at ``path`` was last fully updated; None if it is missing."""
    if not path.is_file():
        return None
    with FeedIndex(path) as index:
        return index.finished_at()


def is_fresh(finished: datetime | None, now: datetime) -> bool:
    return finished is not None and now - finished < MAX_AGE


def full_read_due(host: str, last: datetime | None, now: datetime) -> bool:
    """Whether to read the whole feed, not only the newest products.

    Each store has its own weekday, so full reads are spread over the week.
    """
    if last is None or now - last >= timedelta(days=FULL_READ_DAYS):
        return True
    its_day = zlib.crc32(host.encode()) % FULL_READ_DAYS == now.toordinal() % FULL_READ_DAYS
    return its_day and now - last >= timedelta(hours=12)


def update(
    data_dir: Path,
    *,
    force: bool,
    hosts: Sequence[str] | None = None,
    download: Callable[..., FeedResult] = download_feed,
    now: Callable[[], datetime] = utcnow,
    time_limit: timedelta = TIME_LIMIT,
) -> bool:
    """Refresh the stores in the index, longest-waiting first, and publish it.

    Without ``force``, stores read completely in the last 24 hours are left alone. Stops after
    ``time_limit``; the next run starts with the stores this one did not reach.
    Returns True when the index is up to date, False when no store could be read.
    """
    work, latest = work_path(data_dir), latest_path(data_dir)
    for path in (work, latest):
        _set_aside_if_damaged(path)
    published = finished_at(latest)
    if not force and is_fresh(published, now()):
        print(f"Store index is up to date (finished {published:%Y-%m-%d %H:%M} UTC)")
        return True

    hosts = load_hosts() if hosts is None else hosts
    started = now()
    work.parent.mkdir(parents=True, exist_ok=True)
    with FeedIndex(work) as index, work.with_name("update.log").open("w", buffering=1) as log:

        def report(line: str) -> None:
            print(line)
            print(line, file=log)

        if published is not None:
            # latest.db may have been copied from another machine and hold more history
            index.merge_history(latest)
        tried, refreshed = index.last_attempted(), index.last_refreshed()
        queue = sorted(
            (h for h in hosts if force or h not in refreshed or started - refreshed[h] >= MAX_AGE),
            key=lambda host: tried.get(host, NEVER),
        )
        results = _download_all(index, queue, download, now, started + time_limit, report)
        if queue and not any(r.products or r.error is None for r in results.values()):
            report("No store feed could be read; keeping the previous index")
            return False
        if len(results) == len(queue) or index.finished_at() is None:
            index.finish_run(now())  # else stay stale, so the next update takes the rest
        publish(work, latest)

        problems = {h: "time limit reached" for h in queue if h not in results}
        problems |= {h: r.error for h, r in results.items() if r.error}
        report(f"Store index updated: {len(queue) - len(problems)}/{len(queue)} stores refreshed")
        for host, problem in sorted(problems.items()):
            report(f"  incomplete  {host}: {problem}")
    return True


def _set_aside_if_damaged(path: Path) -> None:
    """Move a damaged index out of the way, keeping it: it may still hold proof."""
    if not path.is_file() or is_intact(path):
        return
    aside = path.with_name(f"{path.name}.damaged")
    number = 1
    while aside.exists():
        number += 1
        aside = path.with_name(f"{path.name}.damaged{number}")
    path.rename(aside)
    print(f"{path.name} is damaged; moved it to {aside.name}")


def _download_all(
    index: FeedIndex,
    hosts: Sequence[str],
    download: Callable[..., FeedResult],
    now: Callable[[], datetime],
    deadline: datetime,
    report: Callable[[str], None],
) -> dict[str, FeedResult]:
    """Download one store at a time, saving each as soon as it finishes.

    Never in parallel: the stores share one allowance, so while one waits out a throttle nothing
    else may be requested. Returns the stores tried; those whose turn never came are absent.
    """
    results: dict[str, FeedResult] = {}
    read_to_end = index.last_read_to_end()
    start = time.monotonic()

    def expired() -> bool:
        return now() >= deadline

    def pause(seconds: float) -> None:
        time.sleep(max(0.0, min(seconds, (deadline - now()).total_seconds())))

    for count, host in enumerate(hosts, 1):
        if expired():
            break
        due = full_read_due(host, read_to_end.get(host), now())
        known = frozenset() if due else index.known_handles(host)
        try:
            result = download(host, expired=expired, sleep=pause, known=known)
        except Exception as e:  # one odd store must not cost the others their update
            result = FeedResult([], f"{type(e).__name__}: {e}")
        index.save_store(
            host,
            result.products,
            error=result.error,
            now=now(),
            read_to_end=result.read_to_end,
        )
        results[host] = result
        elapsed = time.monotonic() - start
        eta = elapsed / count * (len(hosts) - count)
        what = "newest products" if result.newest_only else "products"
        note = f" ({result.error})" if result.error else ""
        report(
            f"[{count}/{len(hosts)}] {host}: {len(result.products)} {what}{note}, "
            f"{elapsed:.0f}s elapsed, about {eta:.0f}s left"
        )
    return results


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="run.py stores", description="Update the local index of store product feeds"
    )
    parser.add_argument("--force", action="store_true", help="Update even if under 24 hours old")
    parser.add_argument("--data-dir", default="data", help="Data directory")
    parser.add_argument("--debug", action="store_true", help="Accepted for consistency; no effect")
    args = parser.parse_args(argv)
    try:
        return 0 if update(get_data_dir(args.data_dir), force=args.force) else 1
    except KeyboardInterrupt:
        print("Interrupted; the next run starts with the stores not reached")
        return 1
