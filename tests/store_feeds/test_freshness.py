"""Tests for keeping the local index fresh."""

import shutil
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from sotd.store_feeds.db import FeedIndex, Product
from sotd.store_feeds.freshness import REMOTE_SETTING, ensure_fresh, remote_source

NOW = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)
FRESH, STALE = NOW - timedelta(hours=3), NOW - timedelta(days=3)
REMOTE = "someone@private-host:/private/latest.db"


def make_index(path, finished, handle="soap"):
    with FeedIndex(path) as index:
        index.save_store(
            "a.com", [Product(handle, handle, "", "", "", "")], error=None, now=finished
        )
        index.finish_run(finished)
    return path


def handles(path):
    with FeedIndex(path) as index:
        return [row.product.handle for row in index.listings()]


@pytest.fixture
def latest(tmp_path):
    return tmp_path / "data" / "store_feeds" / "latest.db"


class Harness:
    """ensure_fresh with a fake copy command and a fake local update."""

    def __init__(self, tmp_path, latest, snapshot=None, remote: str | None = REMOTE, updates=False):
        self.data_dir = tmp_path / "data"
        self.latest = latest
        self.snapshot = snapshot
        self.updates = updates
        self.env = {"SOTD_STORE_FEEDS_REMOTE": remote} if remote else {}
        self.env_file = tmp_path / "missing.env"
        self.copies = self.update_calls = 0

    def copy(self, cmd, **_kwargs):
        self.copies += 1
        if isinstance(self.snapshot, Exception):
            raise self.snapshot
        if self.snapshot is None:
            return subprocess.CompletedProcess(cmd, 255, "", f"cannot reach {REMOTE}")
        shutil.copyfile(self.snapshot, cmd[-1])
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def update(self, data_dir, *, force, time_limit):
        self.update_calls += 1
        self.time_limit = time_limit
        print("progress line")
        if self.updates:
            make_index(self.latest, NOW, "updated")
        return self.updates

    def run(self):
        return ensure_fresh(
            self.data_dir,
            now=lambda: NOW,
            run=self.copy,
            update=self.update,
            env=self.env,
            env_file=self.env_file,
        )


def test_fresh_index_makes_no_calls(tmp_path, latest):
    make_index(latest, FRESH)
    h = Harness(tmp_path, latest)
    assert h.run() == latest
    assert (h.copies, h.update_calls) == (0, 0)


def test_fresh_snapshot_replaces_stale_index_but_keeps_its_history(tmp_path, latest):
    make_index(latest, STALE, "old")
    h = Harness(tmp_path, latest, make_index(tmp_path / "snap.db", FRESH, "new"))
    assert handles(h.run()) == ["new", "old"]
    assert h.update_calls == 0
    assert [p.name for p in latest.parent.iterdir()] == ["latest.db"]


def test_first_use_with_remote_copies_snapshot(tmp_path, latest):
    h = Harness(tmp_path, latest, make_index(tmp_path / "snap.db", FRESH, "new"))
    assert handles(h.run()) == ["new"]


def test_stale_snapshot_falls_back_to_local_update(tmp_path, latest):
    make_index(latest, STALE)
    snapshot = make_index(tmp_path / "snap.db", STALE + timedelta(hours=1))
    h = Harness(tmp_path, latest, snapshot, updates=True)
    assert handles(h.run()) == ["soap", "updated"]
    assert h.update_calls == 1


def test_corrupt_snapshot_never_replaces_local_index(tmp_path, latest):
    make_index(latest, STALE, "old")
    corrupt = tmp_path / "snap.db"
    corrupt.write_bytes(make_index(tmp_path / "good.db", FRESH).read_bytes()[:5000])
    assert handles(Harness(tmp_path, latest, corrupt).run()) == ["old"]


def test_older_snapshot_never_replaces_newer_local_index(tmp_path, latest):
    make_index(latest, STALE, "local")
    snapshot = make_index(tmp_path / "snap.db", STALE - timedelta(days=1), "older")
    assert handles(Harness(tmp_path, latest, snapshot).run()) == ["local"]


def test_unset_remote_skips_copy(tmp_path, latest):
    make_index(latest, STALE)
    h = Harness(tmp_path, latest, remote=None, updates=True)
    h.run()
    assert (h.copies, h.update_calls) == (0, 1)
    assert h.time_limit == timedelta(minutes=5)  # someone is waiting for the answer


def test_missing_rsync_falls_back(tmp_path, latest):
    make_index(latest, STALE)
    h = Harness(tmp_path, latest, FileNotFoundError("rsync"), updates=True)
    h.run()
    assert h.update_calls == 1


def test_all_refreshes_fail_uses_old_index_and_reports_age(tmp_path, latest, capsys):
    make_index(latest, STALE, "old")
    assert handles(Harness(tmp_path, latest).run()) == ["old"]
    out = capsys.readouterr()
    assert "store index is 3 days old" in out.err
    assert out.out == ""  # callers print JSON on stdout


@pytest.mark.parametrize("remote", [None, REMOTE])
def test_no_index_does_not_download(tmp_path, latest, remote):
    h = Harness(tmp_path, latest, remote=remote, updates=True)
    with pytest.raises(FileNotFoundError, match=r"python run\.py stores"):
        h.run()
    assert h.update_calls == 0


def test_copy_failure_message_hides_remote(tmp_path, latest, capsys, caplog):
    make_index(latest, STALE)
    Harness(tmp_path, latest).run()
    out = capsys.readouterr()
    shown = out.out + out.err + caplog.text
    assert "could not copy the store index snapshot" in shown
    assert "private" not in shown


def test_env_var_beats_env_file(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text('OTHER=x\nSOTD_STORE_FEEDS_REMOTE="from-file:/p"\n')
    assert remote_source({}, env_file) == "from-file:/p"
    assert remote_source({"SOTD_STORE_FEEDS_REMOTE": "from-env:/p"}, env_file) == "from-env:/p"


def test_missing_env_file_means_no_remote(tmp_path):
    assert remote_source({}, tmp_path / ".env") is None


def test_empty_environment_value_overrides_the_env_file(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(f"{REMOTE_SETTING}=user@host:/path/latest.db\n")
    assert remote_source({REMOTE_SETTING: ""}, env_file) is None
