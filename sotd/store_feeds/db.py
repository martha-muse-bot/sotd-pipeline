"""SQLite index of every product seen in the store feeds."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

# Listings are never deleted: once seen, a product stays as proof that it existed.
_SCHEMA = """
CREATE TABLE IF NOT EXISTS stores (
    host TEXT PRIMARY KEY,
    completed_at TEXT,
    error TEXT,
    attempted_at TEXT NOT NULL,
    refreshed_at TEXT,
    read_to_end_at TEXT
);
CREATE TABLE IF NOT EXISTS products (
    store TEXT NOT NULL,
    handle TEXT NOT NULL,
    title TEXT NOT NULL,
    vendor TEXT NOT NULL,
    product_type TEXT NOT NULL,
    created_at TEXT NOT NULL,
    image_url TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    PRIMARY KEY (store, handle)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

# completed_at: last read with every product present, so a product not in it is gone.
# refreshed_at: last read that went well, even if it only covered the newest products.
# read_to_end_at: last read to the end, unless a later one failed and may have left a gap.
_ADDED_COLUMNS = {
    "refreshed_at": "completed_at",
    "read_to_end_at": "CASE WHEN error IS NULL THEN completed_at END",
}

_MERGE_PRODUCTS = """
INSERT INTO main.products SELECT * FROM other.products WHERE true
ON CONFLICT (store, handle) DO UPDATE SET
    title = CASE WHEN excluded.last_seen > last_seen THEN excluded.title ELSE title END,
    vendor = CASE WHEN excluded.last_seen > last_seen THEN excluded.vendor ELSE vendor END,
    product_type = CASE WHEN excluded.last_seen > last_seen THEN excluded.product_type ELSE product_type END,
    created_at = CASE WHEN excluded.last_seen > last_seen THEN excluded.created_at ELSE created_at END,
    image_url = CASE WHEN excluded.last_seen > last_seen THEN excluded.image_url ELSE image_url END,
    first_seen = MIN(first_seen, excluded.first_seen),
    last_seen = MAX(last_seen, excluded.last_seen)
"""

_MERGE_STORES = """
INSERT INTO main.stores
SELECT host, completed_at, error, attempted_at, refreshed_at, read_to_end_at
FROM other.stores WHERE true
ON CONFLICT (host) DO UPDATE SET
    completed_at = NULLIF(
        MAX(COALESCE(completed_at, ''), COALESCE(excluded.completed_at, '')), ''
    ),
    refreshed_at = NULLIF(
        MAX(COALESCE(refreshed_at, ''), COALESCE(excluded.refreshed_at, '')), ''
    ),
    read_to_end_at = CASE WHEN excluded.attempted_at > attempted_at
        THEN excluded.read_to_end_at ELSE read_to_end_at END,
    error = CASE WHEN excluded.attempted_at > attempted_at THEN excluded.error ELSE error END,
    attempted_at = MAX(attempted_at, excluded.attempted_at)
"""


@dataclass(frozen=True)
class Product:
    handle: str
    title: str
    vendor: str
    product_type: str
    created_at: str
    image_url: str


@dataclass(frozen=True)
class Listing:
    store: str
    product: Product
    first_seen: str
    last_seen: str
    gone: bool

    @property
    def url(self) -> str:
        return f"https://{self.store}/products/{self.product.handle}"


def _text(when: datetime) -> str:
    """Timestamps are stored as UTC ISO text so that text order is time order."""
    return when.astimezone(timezone.utc).isoformat(timespec="microseconds")


class FeedIndex:
    """The index file. Use as a context manager; all access is from one thread."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        try:
            self._db.executescript(_SCHEMA)
            self._add_missing_columns()
        except sqlite3.DatabaseError:
            self._db.close()
            raise

    def __enter__(self) -> FeedIndex:
        return self

    def __exit__(self, *exc: object) -> None:
        self._db.close()

    def _add_missing_columns(self) -> None:
        """Upgrade an index written by an older version."""
        present = {row[1] for row in self._db.execute("PRAGMA table_info(stores)")}
        with self._db:
            for column, value in _ADDED_COLUMNS.items():
                if column not in present:
                    self._db.execute(f"ALTER TABLE stores ADD COLUMN {column} TEXT")
                    self._db.execute(f"UPDATE stores SET {column} = {value}")

    def save_store(
        self,
        host: str,
        products: list[Product],
        *,
        error: str | None,
        now: datetime,
        read_to_end: bool | None = None,
    ) -> None:
        """Record one store's download.

        ``read_to_end`` defaults to whether there was no error. Pass False when only the newest
        products were read, and True with an error for a store past Shopify's product limit.
        """
        seen = _text(now)
        to_end = error is None if read_to_end is None else read_to_end
        ok = error is None or to_end
        with self._db:
            self._db.executemany(
                """
                INSERT INTO products VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (store, handle) DO UPDATE SET
                    title = excluded.title,
                    vendor = excluded.vendor,
                    product_type = excluded.product_type,
                    created_at = excluded.created_at,
                    image_url = excluded.image_url,
                    last_seen = excluded.last_seen
                """,
                [
                    (
                        host,
                        p.handle,
                        p.title,
                        p.vendor,
                        p.product_type,
                        p.created_at,
                        p.image_url,
                        seen,
                        seen,
                    )
                    for p in products
                ],
            )
            self._db.execute(
                """
                INSERT INTO stores VALUES (:host, :completed, :error, :now, :refreshed, :to_end)
                ON CONFLICT (host) DO UPDATE SET
                    completed_at = COALESCE(excluded.completed_at, completed_at),
                    error = excluded.error,
                    attempted_at = excluded.attempted_at,
                    refreshed_at = COALESCE(excluded.refreshed_at, refreshed_at),
                    read_to_end_at = CASE WHEN :no_gap
                        THEN COALESCE(excluded.read_to_end_at, read_to_end_at) END
                """,
                {
                    "host": host,
                    "completed": seen if to_end and error is None else None,
                    "error": error,
                    "now": seen,
                    "refreshed": seen if ok else None,
                    "to_end": seen if to_end else None,
                    # products saved before a failure hide any new ones below them
                    "no_gap": ok or not products,
                },
            )

    def last_refreshed(self) -> dict[str, datetime]:
        """When each store was last read without trouble; stores that never were are absent."""
        return self._store_times("refreshed_at")

    def last_read_to_end(self) -> dict[str, datetime]:
        """When each store was last read to the end; absent if a later read failed."""
        return self._store_times("read_to_end_at")

    def known_handles(self, host: str) -> set[str]:
        rows = self._db.execute("SELECT handle FROM products WHERE store = ?", (host,))
        return {handle for (handle,) in rows}

    def last_attempted(self) -> dict[str, datetime]:
        """When each store was last tried, whether or not it could be read completely."""
        return self._store_times("attempted_at")

    def _store_times(self, column: str) -> dict[str, datetime]:
        rows = self._db.execute(f"SELECT host, {column} FROM stores WHERE {column} IS NOT NULL")
        return {host: datetime.fromisoformat(when) for host, when in rows}

    def merge_history(self, other: Path) -> None:
        """Add everything another index has seen; the most recent sighting wins on details."""
        with FeedIndex(other):
            pass  # upgrades an older file, so that the columns match
        self._db.execute("ATTACH DATABASE ? AS other", (str(other),))
        try:
            with self._db:
                self._db.execute(_MERGE_PRODUCTS)
                self._db.execute(_MERGE_STORES)
        finally:
            self._db.execute("DETACH DATABASE other")

    def finish_run(self, now: datetime) -> None:
        self._set_time("finished_at", now)

    def finished_at(self) -> datetime | None:
        return self._get_time("finished_at")

    def incomplete_stores(self) -> dict[str, str]:
        rows = self._db.execute(
            "SELECT host, error FROM stores WHERE error IS NOT NULL ORDER BY host"
        )
        return dict(rows)

    def listings(self) -> Iterator[Listing]:
        rows = self._db.execute("""
            SELECT p.store, p.handle, p.title, p.vendor, p.product_type, p.created_at,
                   p.image_url, p.first_seen, p.last_seen,
                   p.last_seen < COALESCE(s.completed_at, '')
            FROM products p JOIN stores s ON s.host = p.store
            ORDER BY p.store, p.handle
            """)
        for store, *product, first_seen, last_seen, gone in rows:
            yield Listing(store, Product(*product), first_seen, last_seen, bool(gone))

    def _get_time(self, key: str) -> datetime | None:
        row = self._db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return datetime.fromisoformat(row[0]) if row else None

    def _set_time(self, key: str, when: datetime) -> None:
        with self._db:
            self._db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, _text(when)))


def is_intact(path: Path) -> bool:
    """Whether an existing file is a readable, undamaged database."""
    db = sqlite3.connect(path)
    try:
        return db.execute("PRAGMA quick_check").fetchone() == ("ok",)
    except sqlite3.DatabaseError:
        return False
    finally:
        db.close()


def publish(work: Path, latest: Path) -> None:
    """Replace ``latest`` with a consistent copy of ``work``; readers never see half a file."""
    temp = latest.with_name(f"{latest.name}.tmp")
    temp.unlink(missing_ok=True)
    source, target = sqlite3.connect(work), sqlite3.connect(temp)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    if not is_intact(temp):
        temp.unlink()
        raise sqlite3.DatabaseError(f"{work.name} is damaged; {latest.name} was not replaced")
    os.replace(temp, latest)
