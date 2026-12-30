"""Tests for the ``stores`` step."""

import time
from datetime import datetime, timedelta, timezone

import pytest

import run as pipeline
from sotd.store_feeds.client import FeedResult
from sotd.store_feeds.db import FeedIndex, Product
from sotd.store_feeds.hosts import add_hosts, load_hosts
from sotd.store_feeds.run import update

NOW = datetime(2026, 12, 29, 8, tzinfo=timezone.utc)
HOSTS = ["a.com", "b.com", "c.com"]


def product(handle):
    return Product(handle, handle, "V", "Soap", "", "")


class Downloads:
    """Fake downloader: records calls; ``fail`` maps host -> error text or exception."""

    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail or {}

    def __call__(self, host, **_kwargs):
        self.calls.append(host)
        problem = self.fail.get(host)
        if isinstance(problem, BaseException):
            raise problem
        return FeedResult([] if problem else [product(f"{host}-soap")], problem)


def run_update(data_dir, downloads, *, force=True, now=NOW, hosts=HOSTS):
    return update(data_dir, force=force, hosts=hosts, download=downloads, now=lambda: now)


def stores_in(path):
    with FeedIndex(path) as index:
        return {row.store for row in index.listings()}


def test_first_run_publishes_every_store(tmp_path):
    assert run_update(tmp_path, Downloads(), force=False) is True
    assert stores_in(tmp_path / "store_feeds" / "latest.db") == set(HOSTS)


def test_skips_when_finished_under_24h_ago(tmp_path):
    run_update(tmp_path, Downloads())
    again = Downloads()
    assert run_update(tmp_path, again, force=False, now=NOW + timedelta(hours=23)) is True
    assert again.calls == []


def test_runs_when_finished_over_24h_ago(tmp_path):
    run_update(tmp_path, Downloads())
    again = Downloads()
    run_update(tmp_path, again, force=False, now=NOW + timedelta(hours=25))
    assert again.calls == HOSTS


def test_force_runs_when_fresh(tmp_path):
    run_update(tmp_path, Downloads())
    again = Downloads()
    run_update(tmp_path, again, now=NOW + timedelta(hours=1))
    assert again.calls == HOSTS


def test_rerun_after_crash_starts_with_stores_not_done(tmp_path):
    with pytest.raises(KeyboardInterrupt):
        run_update(tmp_path, Downloads({"b.com": KeyboardInterrupt()}))
    again = Downloads()
    assert run_update(tmp_path, again, now=NOW + timedelta(hours=1)) is True
    assert again.calls == ["b.com", "c.com", "a.com"]


def test_time_limit_stops_run_and_next_run_continues(tmp_path):
    clock = [NOW]

    class Slow(Downloads):
        def __call__(self, host, **kwargs):
            clock[0] += timedelta(hours=4)
            return super().__call__(host, **kwargs)

    def run_slow(downloads):
        return update(
            tmp_path,
            force=True,
            hosts=HOSTS,
            download=downloads,
            now=lambda: clock[0],
        )

    first, second = Slow(), Slow()
    assert run_slow(first) is True
    assert first.calls == ["a.com", "b.com"]
    assert stores_in(tmp_path / "store_feeds" / "latest.db") == {"a.com", "b.com"}
    clock[0] = NOW + timedelta(days=1)
    run_slow(second)
    assert second.calls == ["c.com", "a.com"]


def test_dropped_product_survives_later_runs(tmp_path):
    run_update(tmp_path, Downloads())

    def emptied(host, **_kwargs):
        return FeedResult([], None)

    for day in (1, 2, 3):
        run_update(tmp_path, emptied, now=NOW + timedelta(days=day))
    with FeedIndex(tmp_path / "store_feeds" / "latest.db") as index:
        rows = list(index.listings())
    assert len(rows) == 3 and all(row.gone for row in rows)


def test_one_failing_store_does_not_fail_run(tmp_path, capsys):
    assert run_update(tmp_path, Downloads({"b.com": "page 1: HTTP 500"})) is True
    latest = tmp_path / "store_feeds" / "latest.db"
    assert stores_in(latest) == {"a.com", "c.com"}
    with FeedIndex(latest) as index:
        assert index.incomplete_stores() == {"b.com": "page 1: HTTP 500"}
    assert "b.com: page 1: HTTP 500" in capsys.readouterr().out


def test_unexpected_error_in_one_store_is_recorded(tmp_path):
    assert run_update(tmp_path, Downloads({"b.com": KeyError("handle")})) is True
    with FeedIndex(tmp_path / "store_feeds" / "latest.db") as index:
        assert index.incomplete_stores() == {"b.com": "KeyError: 'handle'"}


def test_all_stores_failing_returns_false_and_keeps_latest(tmp_path):
    run_update(tmp_path, Downloads())
    latest = tmp_path / "store_feeds" / "latest.db"
    before = latest.read_bytes()
    offline = Downloads(dict.fromkeys(HOSTS, "page 1: ConnectionError"))
    assert run_update(tmp_path, offline, now=NOW + timedelta(days=2)) is False
    assert latest.read_bytes() == before


def test_work_db_seeded_from_newer_latest(tmp_path):
    other = tmp_path / "other"
    run_update(tmp_path, Downloads(), hosts=["a.com"])
    run_update(other, Downloads(), hosts=["history.com"], now=NOW + timedelta(days=1))
    copied = (other / "store_feeds" / "latest.db").read_bytes()
    (tmp_path / "store_feeds" / "latest.db").write_bytes(copied)
    run_update(tmp_path, Downloads(), hosts=["a.com"], now=NOW + timedelta(days=3))
    assert stores_in(tmp_path / "store_feeds" / "latest.db") == {"history.com", "a.com"}


def test_add_hosts_keeps_file_sorted_and_unique(tmp_path):
    path = tmp_path / "hosts.txt"
    path.write_text("b.com\n")
    assert add_hosts(["a.com", "b.com", "a.com"], path) == ["a.com"]
    assert load_hosts(path) == ["a.com", "b.com"]


def test_tracked_host_list_is_valid():
    hosts = load_hosts()
    assert "stirlingsoap.com" in hosts and "pasteurpharmacy.com" in hosts
    assert hosts == sorted(set(hosts))


def test_run_phase_passes_only_supported_args_to_stores(monkeypatch):
    seen = []
    monkeypatch.setattr("sotd.store_feeds.run.main", lambda argv: seen.append(argv) or 0)
    args = ["--month", "2026-12", "--force", "--data-dir", "x", "--debug", "--max-workers", "4"]
    assert pipeline.run_phase("stores", args)[0] == 0
    assert seen == [["--force", "--data-dir", "x", "--debug"]]


def test_failing_stores_do_not_go_first_every_night(tmp_path):
    clock = [NOW]

    class Slow(Downloads):
        def __call__(self, host, **kwargs):
            clock[0] += timedelta(hours=4)
            return super().__call__(host, **kwargs)

    nights = [Slow({"a.com": "page 1: still throttled after 30 waits"}) for _ in range(3)]
    for night, downloads in enumerate(nights):
        clock[0] = NOW + timedelta(days=night)
        update(
            tmp_path,
            force=True,
            hosts=HOSTS,
            download=downloads,
            now=lambda: clock[0],
        )
    assert [n.calls for n in nights] == [["a.com", "b.com"], ["c.com", "a.com"], ["b.com", "c.com"]]


def test_waits_never_run_past_the_time_limit(tmp_path):
    waited = []

    def throttled(host, *, sleep, **_kwargs):
        start = time.monotonic()
        sleep(900)
        waited.append(time.monotonic() - start)
        return FeedResult([], "x")

    limit = timedelta(milliseconds=50)
    # A fixed clock, so that a slow machine cannot use up the limit before the store's turn
    update(
        tmp_path,
        force=True,
        hosts=["a.com"],
        download=throttled,
        now=lambda: NOW,
        time_limit=limit,
    )
    assert waited[0] < 5


def test_killed_update_continues_without_repeating_stores(tmp_path):
    with pytest.raises(KeyboardInterrupt):
        run_update(tmp_path, Downloads({"b.com": KeyboardInterrupt()}), force=False)
    again = Downloads()
    run_update(tmp_path, again, force=False, now=NOW + timedelta(hours=1))
    assert again.calls == ["b.com", "c.com"]
    assert stores_in(tmp_path / "store_feeds" / "latest.db") == set(HOSTS)


def test_cut_short_update_is_published_but_not_counted_as_fresh(tmp_path):
    run_update(tmp_path, Downloads())
    clock = [NOW + timedelta(days=2)]

    def slow(host, **_kwargs):
        clock[0] += timedelta(hours=4)
        return FeedResult([product(f"{host}-new")], None)

    update(tmp_path, force=False, hosts=HOSTS, download=slow, now=lambda: clock[0])
    latest = tmp_path / "store_feeds" / "latest.db"
    with FeedIndex(latest) as index:
        assert "a.com-new" in {row.product.handle for row in index.listings()}
        assert index.finished_at() == NOW
    rest = Downloads()
    run_update(tmp_path, rest, force=False, now=clock[0])
    assert rest.calls == ["c.com"]


@pytest.mark.parametrize("damaged", ["work.db", "latest.db"])
def test_damaged_index_file_is_set_aside_and_rebuilt_from_the_other(tmp_path, damaged):
    run_update(tmp_path, Downloads(), hosts=["history.com"])
    folder = tmp_path / "store_feeds"
    bad = (folder / damaged).read_bytes()[:6000] + b"x" * 9000
    (folder / damaged).write_bytes(bad)
    assert run_update(tmp_path, Downloads(), now=NOW + timedelta(days=1)) is True
    assert stores_in(folder / "latest.db") == {"history.com", *HOSTS}
    assert (folder / f"{damaged}.damaged").read_bytes() == bad  # may still hold proof


def test_progress_is_written_to_a_log_file(tmp_path):
    run_update(tmp_path, Downloads({"b.com": "page 1: HTTP 500"}))
    log = (tmp_path / "store_feeds" / "update.log").read_text()
    assert "[1/3] a.com: 1 products" in log
    assert "Store index updated: 2/3" in log


class Recorder(Downloads):
    """Records which stores were read in full (nothing passed as already known)."""

    def __init__(self, fail=None):
        super().__init__(fail)
        self.full = []

    def __call__(self, host, *, known, **kwargs):
        result = super().__call__(host, **kwargs)
        if not known:
            self.full.append(host)
            return result
        return FeedResult(result.products, result.error, newest_only=result.error is None)


def test_known_products_are_passed_after_a_full_read(tmp_path):
    seen = {}

    def download(host, *, known, **_kwargs):
        seen[host] = known
        return FeedResult([product(f"{host}-soap")], None)

    run_update(tmp_path, download, hosts=["a.com"])
    assert not seen["a.com"]
    run_update(tmp_path, download, hosts=["a.com"], now=NOW + timedelta(hours=1))
    assert seen["a.com"] == {"a.com-soap"}


def test_every_store_is_read_in_full_once_a_week_and_not_all_on_one_night(tmp_path):
    hosts = [f"store{n}.com" for n in range(40)]
    run_update(tmp_path, first := Recorder(), hosts=hosts)
    assert len(first.full) == 40
    weeks = []
    for week in range(2):
        nights = []
        for night in range(1, 8):
            # runs start a little earlier or later each night
            when = NOW + timedelta(days=7 * week + night, minutes=(-1) ** night * 20)
            run_update(tmp_path, recorder := Recorder(), hosts=hosts, now=when)
            assert len(recorder.calls) == 40
            nights.append(recorder.full)
        weeks.append(nights)
    for nights in weeks:
        assert sorted(sum(nights, [])) == sorted(hosts)
        assert max(len(n) for n in nights) < 15


def test_store_overdue_for_a_full_read_gets_one(tmp_path):
    run_update(tmp_path, Recorder())
    run_update(tmp_path, late := Recorder(), now=NOW + timedelta(days=30))
    assert late.full == HOSTS


def test_store_that_failed_partway_is_read_in_full_next_time(tmp_path):
    def partway(host, **_kwargs):
        error = "page 2: x" if host == "b.com" else None
        return FeedResult([product(f"{host}-new")], error, newest_only=error is None)

    run_update(tmp_path, Recorder())
    run_update(tmp_path, partway, now=NOW + timedelta(hours=1))
    run_update(tmp_path, after := Recorder(), now=NOW + timedelta(hours=2))
    assert after.full == ["b.com"]


def test_store_that_failed_on_its_first_page_is_not_read_in_full(tmp_path):
    run_update(tmp_path, Recorder())
    run_update(tmp_path, Recorder({"b.com": "page 1: x"}), now=NOW + timedelta(hours=1))
    run_update(tmp_path, after := Recorder(), now=NOW + timedelta(hours=2))
    assert after.full == []


def test_newest_only_store_counts_as_refreshed(tmp_path):
    run_update(tmp_path, Recorder())
    later = NOW + timedelta(hours=1)
    run_update(tmp_path, Recorder(), now=later)
    log = (tmp_path / "store_feeds" / "update.log").read_text()
    assert "a.com: 1 newest products" in log
    assert "Store index updated: 3/3" in log
    with FeedIndex(tmp_path / "store_feeds" / "latest.db") as index:
        assert set(index.last_refreshed().values()) == {later}


def test_nothing_else_is_requested_while_a_throttled_store_waits(tmp_path):
    """Stores share one allowance, so a request during a wait could prolong the block."""
    active, overlaps = [], []

    def throttled(host, *, sleep, **_kwargs):
        overlaps.extend(active)
        active.append(host)
        sleep(0.05)
        active.remove(host)
        return FeedResult([product(host)], None)

    assert update(tmp_path, force=True, hosts=HOSTS, download=throttled) is True
    assert overlaps == []
