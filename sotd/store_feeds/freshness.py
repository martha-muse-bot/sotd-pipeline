"""Make sure lookups use an index under 24 hours old."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Mapping
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sotd.store_feeds.db import FeedIndex, is_intact
from sotd.store_feeds.hosts import REPO_ROOT
from sotd.store_feeds.run import finished_at, is_fresh, latest_path, utcnow
from sotd.store_feeds.run import update as update_index

REMOTE_SETTING = "SOTD_STORE_FEEDS_REMOTE"
ENV_FILE = REPO_ROOT / ".env"
UPDATE_LIMIT = timedelta(minutes=5)  # someone is waiting for this lookup


def remote_source(env: Mapping[str, str] = os.environ, env_file: Path = ENV_FILE) -> str | None:
    """Where to copy a snapshot from, or None. The value is private: never print it."""
    if REMOTE_SETTING in env:
        return env[REMOTE_SETTING] or None  # empty turns copying off, whatever .env says
    if not env_file.is_file():
        return None
    for line in env_file.read_text().splitlines():
        key, _, value = line.partition("=")
        if key.strip() == REMOTE_SETTING:
            return value.strip().strip("\"'") or None
    return None


def ensure_fresh(
    data_dir: Path,
    *,
    now: Callable[[], datetime] = utcnow,
    run: Callable[..., Any] = subprocess.run,
    update: Callable[..., bool] = update_index,
    env: Mapping[str, str] = os.environ,
    env_file: Path = ENV_FILE,
) -> Path:
    """Return the index path, first refreshing it if it is stale.

    Tries a snapshot copy, then a local update, then settles for the old index. Never starts a
    first download by itself; that is large, so it raises FileNotFoundError instead.
    """
    latest = latest_path(data_dir)
    if is_fresh(_readable_finished_at(latest), now()):
        return latest

    source = remote_source(env, env_file)
    if source is not None:
        _copy_snapshot(source, latest, run)
    finished = _readable_finished_at(latest)
    if finished is None:
        raise FileNotFoundError("no store index yet; build one with: python run.py stores")
    if is_fresh(finished, now()):
        return latest

    _note("store index is over 24 hours old; updating it")
    try:
        with redirect_stdout(sys.stderr):
            updated = update(data_dir, force=False, time_limit=UPDATE_LIMIT)
    except (OSError, sqlite3.Error) as e:
        _note(f"store index update failed: {type(e).__name__}")
        updated = False
    if not updated:
        _note(f"store index is {_describe(now() - finished)} old")
    return latest


def _copy_snapshot(source: str, latest: Path, run: Callable[..., Any]) -> None:
    """Copy the snapshot and keep it only if it is intact and newer than the local index."""
    latest.parent.mkdir(parents=True, exist_ok=True)
    temp = latest.with_name("snapshot.tmp")
    ssh = "ssh -o BatchMode=yes -o ConnectTimeout=10"
    try:
        result = run(
            ["rsync", "-a", "--timeout=60", "-e", ssh, source, str(temp)],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            # rsync's own message names the private host, so it is not repeated
            _note(f"could not copy the store index snapshot (rsync exit {result.returncode})")
            return
        local, copied = _readable_finished_at(latest), _readable_finished_at(temp)
        if copied is None:
            _note("the copied store index snapshot is damaged; ignoring it")
        elif local is None or copied > local:
            if local is not None:
                with FeedIndex(temp) as index:
                    index.merge_history(latest)  # keep anything only this machine saw
            os.replace(temp, latest)
    except (OSError, sqlite3.Error) as e:
        _note(f"could not copy the store index snapshot ({type(e).__name__})")
    finally:
        temp.unlink(missing_ok=True)


def _readable_finished_at(path: Path) -> datetime | None:
    """finished_at, or None when the file is missing, damaged or was never completed."""
    if not path.is_file():
        return None
    try:
        return finished_at(path) if is_intact(path) else None
    except sqlite3.DatabaseError:
        return None


def _describe(age: timedelta) -> str:
    return f"{age.days} days" if age.days >= 2 else f"{age.total_seconds() / 3600:.0f} hours"


def _note(message: str) -> None:
    print(message, file=sys.stderr)
