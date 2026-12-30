"""The ``stores`` step: update the local index of store product feeds."""

from __future__ import annotations

import argparse
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from queue import SimpleQueue

from sotd.store_feeds.client import FeedResult
from sotd.store_feeds.client import download as download_feed
from sotd.store_feeds.db import FeedIndex, is_intact, publish
from sotd.store_feeds.hosts import load_hosts
from sotd.utils.data_dir import get_data_dir

MAX_AGE = timedelta(hours=24)
TIME_LIMIT = timedelta(hours=6)
WORKERS = 4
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


def update(
    data_dir: Path,
    *,
    force: bool,
    hosts: Sequence[str] | None = None,
    download: Callable[..., FeedResult] = download_feed,
    now: Callable[[], datetime] = utcnow,
    workers: int = WORKERS,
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
        results = _download_all(index, queue, download, now, started + time_limit, workers, report)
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
    workers: int,
    report: Callable[[str], None],
) -> dict[str, FeedResult]:
    """Download in parallel; save each store from this thread as soon as it finishes.

    Returns the stores that were tried; those whose turn never came are absent.
    """
    stop = threading.Event()
    results: dict[str, FeedResult] = {}

    def expired() -> bool:
        return stop.is_set() or now() >= deadline

    def pause(seconds: float) -> None:
        stop.wait(max(0.0, min(seconds, (deadline - now()).total_seconds())))

    def visit(host: str) -> FeedResult | None:
        return None if expired() else download(host, expired=expired, sleep=pause)

    finished: SimpleQueue[Future[FeedResult | None]] = SimpleQueue()
    start = time.monotonic()
    pool = ThreadPoolExecutor(workers)
    try:
        names = {pool.submit(visit, host): host for host in hosts}
        for future in names:
            future.add_done_callback(finished.put)
        for count in range(1, len(names) + 1):
            future = finished.get()
            host = names[future]
            try:
                result = future.result()
            except Exception as e:  # one odd store must not cost the others their update
                result = FeedResult([], f"{type(e).__name__}: {e}")
            if result is None:
                continue  # out of time before this store's turn
            index.save_store(host, result.products, error=result.error, now=now())
            results[host] = result
            elapsed = time.monotonic() - start
            eta = elapsed / count * (len(names) - count)
            note = f" ({result.error})" if result.error else ""
            report(
                f"[{count}/{len(names)}] {host}: {len(result.products)} products{note}, "
                f"{elapsed:.0f}s elapsed, about {eta:.0f}s left"
            )
    finally:
        stop.set()  # wakes waiting downloads, so Ctrl-C does not hang
        pool.shutdown(wait=False, cancel_futures=True)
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
