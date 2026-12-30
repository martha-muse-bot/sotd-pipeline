"""Tests for the store feed SQLite index."""

import sqlite3
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from sotd.store_feeds.db import FeedIndex, Product, publish

D1 = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
D2 = D1 + timedelta(days=1)
SOAP = Product(
    handle="yue-shave-soap",
    title="Yue Shave Soap 3oz",
    vendor="Stirling Soap Company",
    product_type="Shave Soap",
    created_at="2026-11-16T10:00:00-06:00",
    image_url="https://img.example/yue.jpg",
)


@pytest.fixture
def index(tmp_path):
    with FeedIndex(tmp_path / "work.db") as idx:
        yield idx


def test_resave_keeps_first_seen_and_moves_last_seen(index):
    index.save_store("a.com", [SOAP], error=None, now=D1)
    index.save_store("a.com", [SOAP], error=None, now=D2)
    [row] = index.listings()
    assert (row.first_seen[:10], row.last_seen[:10], row.gone) == (
        "2026-12-01",
        "2026-12-02",
        False,
    )
    assert row.product == SOAP


def test_missing_after_complete_download_is_gone_but_kept(index):
    index.save_store("a.com", [SOAP], error=None, now=D1)
    index.save_store("a.com", [], error=None, now=D2)
    assert [r.gone for r in index.listings()] == [True]


def test_missing_after_failed_download_is_not_gone(index):
    index.save_store("a.com", [SOAP], error=None, now=D1)
    index.save_store("a.com", [], error="page 9: HTTP 500", now=D2)
    assert [r.gone for r in index.listings()] == [False]
    assert index.incomplete_stores() == {"a.com": "page 9: HTTP 500"}


def test_complete_download_clears_earlier_error(index):
    index.save_store("a.com", [], error="page 1: HTTP 500", now=D1)
    index.save_store("a.com", [SOAP], error=None, now=D2)
    assert index.incomplete_stores() == {}


def test_finished_at_is_remembered(index):
    assert index.finished_at() is None
    index.finish_run(D1)
    assert index.finished_at() == D1


def test_last_refreshed_ignores_failed_downloads(index):
    index.save_store("a.com", [SOAP], error=None, now=D1)
    index.save_store("a.com", [], error="page 1: HTTP 500", now=D2)
    index.save_store("never.com", [], error="page 1: HTTP 500", now=D2)
    assert index.last_refreshed() == {"a.com": D1}


def other(handle):
    return replace(SOAP, handle=handle)


def test_merge_keeps_history_only_the_other_index_has(index, tmp_path):
    index.save_store("a.com", [SOAP], error=None, now=D2)
    with FeedIndex(tmp_path / "other.db") as older:
        older.save_store("a.com", [SOAP, other("dropped")], error=None, now=D1)
        older.save_store("b.com", [other("b-soap")], error=None, now=D1)
    index.merge_history(tmp_path / "other.db")
    rows = {(r.store, r.product.handle): r for r in index.listings()}
    assert set(rows) == {
        ("a.com", SOAP.handle),
        ("a.com", "dropped"),
        ("b.com", "b-soap"),
    }
    assert rows["a.com", SOAP.handle].first_seen[:10] == "2026-12-01"
    assert rows["a.com", SOAP.handle].last_seen[:10] == "2026-12-02"
    assert rows["a.com", "dropped"].gone is True
    assert rows["b.com", "b-soap"].gone is False


def test_merge_prefers_most_recent_details(index, tmp_path):
    index.save_store("a.com", [replace(SOAP, title="Old title")], error=None, now=D1)
    with FeedIndex(tmp_path / "other.db") as newer:
        newer.save_store("a.com", [SOAP], error=None, now=D2)
    index.merge_history(tmp_path / "other.db")
    [row] = index.listings()
    assert (row.product.title, row.first_seen[:10], row.last_seen[:10]) == (
        SOAP.title,
        "2026-12-01",
        "2026-12-02",
    )
    assert index.last_refreshed() == {"a.com": D2}


def test_publish_replaces_latest_atomically(index, tmp_path):
    latest = tmp_path / "latest.db"
    latest.write_bytes(b"old")
    index.save_store("a.com", [SOAP], error=None, now=D1)
    publish(tmp_path / "work.db", latest)
    with FeedIndex(latest) as copy:
        assert [r.product for r in copy.listings()] == [SOAP]
    assert sorted(p.name for p in tmp_path.glob("latest*")) == ["latest.db"]


def test_listing_url(index):
    index.save_store("a.com", [SOAP], error=None, now=D1)
    [row] = index.listings()
    assert row.url == "https://a.com/products/yue-shave-soap"


def test_publish_refuses_a_damaged_index(tmp_path):
    work, latest = tmp_path / "work.db", tmp_path / "latest.db"
    with FeedIndex(work) as idx:
        idx.save_store("a.com", [SOAP] * 1, error=None, now=D1)
    publish(work, latest)
    good = latest.read_bytes()
    work.write_bytes(work.read_bytes()[:8192] + b"x" * (len(good) - 8192))
    with pytest.raises(sqlite3.DatabaseError):
        publish(work, latest)
    assert latest.read_bytes() == good


def test_newest_only_read_refreshes_but_marks_nothing_gone(index):
    index.save_store("a.com", [SOAP, other("old")], error=None, now=D1)
    index.save_store("a.com", [SOAP], error=None, now=D2, read_to_end=False)
    assert not any(r.gone for r in index.listings())
    assert index.last_refreshed() == {"a.com": D2}
    assert index.last_read_to_end() == {"a.com": D1}


def test_failed_read_requires_reading_to_the_end_again(index):
    index.save_store("a.com", [SOAP], error=None, now=D1)
    index.save_store("a.com", [other("new")], error="page 2: HTTP 500", now=D2)
    assert index.last_read_to_end() == {}
    assert index.last_refreshed() == {"a.com": D1}


def test_very_large_store_read_to_end_is_refreshed_but_never_marks_gone(index):
    index.save_store("a.com", [SOAP, other("old")], error="over", now=D1, read_to_end=True)
    index.save_store("a.com", [SOAP], error="over", now=D2, read_to_end=True)
    assert not any(r.gone for r in index.listings())
    assert index.last_refreshed() == index.last_read_to_end() == {"a.com": D2}


def test_known_handles(index):
    index.save_store("a.com", [SOAP, other("x")], error=None, now=D1)
    index.save_store("b.com", [other("y")], error=None, now=D1)
    assert index.known_handles("a.com") == {SOAP.handle, "x"}


def test_merge_does_not_hide_a_failed_read(index, tmp_path):
    index.save_store("a.com", [other("new")], error="page 2: HTTP 500", now=D2)
    with FeedIndex(tmp_path / "other.db") as older:
        older.save_store("a.com", [SOAP], error=None, now=D1)
    index.merge_history(tmp_path / "other.db")
    assert index.last_read_to_end() == {}
    assert index.last_refreshed() == {"a.com": D1}


def old_index(path):
    """An index written before newest-only reads existed."""
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE stores (host TEXT PRIMARY KEY, completed_at TEXT, error TEXT,
                             attempted_at TEXT NOT NULL);
        CREATE TABLE products (store TEXT NOT NULL, handle TEXT NOT NULL, title TEXT NOT NULL,
            vendor TEXT NOT NULL, product_type TEXT NOT NULL, created_at TEXT NOT NULL,
            image_url TEXT NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
            PRIMARY KEY (store, handle)) WITHOUT ROWID;
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)
    when = D1.isoformat(timespec="microseconds")
    db.execute("INSERT INTO stores VALUES ('ok.com', ?, NULL, ?)", (when, when))
    db.execute("INSERT INTO stores VALUES ('failed.com', ?, 'page 5: x', ?)", (when, when))
    db.execute(
        "INSERT INTO products VALUES ('ok.com', 'h', 'T', 'V', '', '', '', ?, ?)", (when, when)
    )
    db.commit()
    db.close()


def test_older_index_is_upgraded_on_opening(tmp_path):
    old_index(tmp_path / "old.db")
    for _ in range(2):  # opening it again changes nothing
        with FeedIndex(tmp_path / "old.db") as idx:
            assert idx.last_read_to_end() == {"ok.com": D1}
            assert idx.last_refreshed() == {"ok.com": D1, "failed.com": D1}
            assert len(list(idx.listings())) == 1


def test_merges_an_older_index(index, tmp_path):
    old_index(tmp_path / "old.db")
    index.merge_history(tmp_path / "old.db")
    assert index.last_read_to_end() == {"ok.com": D1}
    assert index.known_handles("ok.com") == {"h"}


def test_failure_that_saved_nothing_leaves_no_gap(index):
    index.save_store("a.com", [SOAP], error=None, now=D1)
    index.save_store("a.com", [], error="page 1: still throttled after 30 waits", now=D2)
    assert index.last_read_to_end() == {"a.com": D1}
