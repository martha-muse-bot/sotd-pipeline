import subprocess
from pathlib import Path

import pytest

from sotd.pipeline_supervisor.loop import run_nightly, sync_match_inputs
from sotd.pipeline_supervisor.metrics import (
    consecutive_failures,
    last_run_status,
    phase_duration_seconds,
    run_duration_seconds,
)

PHASE_STDOUT = (
    "Phase Breakdown:\n"
    "  Phase 1 (fetch):   12.34s OK\n"
    "  Phase 2 (extract):   0.56s OK\n"
    "  Phase 3 (match):   3.21s OK\n"
    "  Phase 4 (enrich):   1.11s OK\n"
    "  Phase 5 (aggregate):   2.00s OK\n"
)
CATCHUP_STDOUT = (
    "Phase Breakdown:\n"
    "  Phase 1 (match):   9.00s OK\n"
    "  Phase 2 (enrich):   5.00s OK\n"
    "  Phase 3 (aggregate):   4.00s OK\n"
)


def fake_runner_ok(cmd, **kw):
    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")


def setup_dirs(tmp_path: Path):
    repo = tmp_path / "repo"
    data = tmp_path / "data"
    bundle = tmp_path / "bundle"
    for d in (repo, data, bundle):
        d.mkdir()
    # Operator-authored match inputs in the checkout (/app/data)
    app_data = repo / "data"
    app_data.mkdir()
    (app_data / "soaps.yaml").write_text("a: 1\n")
    (app_data / "correct_matches").mkdir()
    (app_data / "correct_matches" / "soap.yaml").write_text("m: [x]\n")
    # Bundle source the real publish verifier accepts (happy path + catch-up publish).
    agg = data / "aggregated"
    for sub in ("product_usage", "user_analysis", "annual"):
        (agg / sub).mkdir(parents=True)
        (agg / sub / "2026-10.json").write_text("{}")
    (agg / "2026-10.json").write_text("{}")
    return repo, data, bundle


def test_run_nightly_happy_path_no_catchup(tmp_path, monkeypatch):
    repo, data, bundle = setup_dirs(tmp_path)
    (data / ".catalog_hash").write_text("h1")  # stored == new -> no drift, no catch-up
    monkeypatch.setattr("sotd.pipeline_supervisor.loop.catalog_hash", lambda d: "h1")
    result = run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=fake_runner_ok,
        months=("2026-10", "2026-09"),
        all_months=("2026-10", "2026-05"),
    )
    assert result.published is True
    assert result.catchup_ran is False
    assert result.phases["pull"] is True
    assert result.phases["fetch"] is True
    assert result.phases["publish"] is True
    # months_processed counts MONTHS (2 on a 2-month night), not phase-runs
    assert result.months_processed == 2


def test_single_monthly_command_per_month(tmp_path, monkeypatch):
    repo, data, bundle = setup_dirs(tmp_path)
    (data / ".catalog_hash").write_text("h1")
    monkeypatch.setattr("sotd.pipeline_supervisor.loop.catalog_hash", lambda d: "h1")
    calls = []

    def runner(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=runner,
        months=("2026-10", "2026-09"),
        all_months=("2026-10", "2026-05"),
    )
    pipeline_calls = [c for c in calls if c[:2] == ["python", "run.py"] and "stores" not in c]
    assert pipeline_calls == [
        ["python", "run.py", "--month", "2026-10", "--force", "fetch:aggregate"],
        ["python", "run.py", "--month", "2026-09", "--force", "fetch:aggregate"],
    ]


def test_sync_copies_catalog_updates_into_data_volume(tmp_path, monkeypatch):
    repo, data, bundle = setup_dirs(tmp_path)
    (data / ".catalog_hash").write_text("old")
    # Catalog update arrives via git pull: /app/data/soaps.yaml changed
    (repo / "data" / "soaps.yaml").write_text("a: 2\n")
    monkeypatch.setattr(
        "sotd.pipeline_supervisor.loop.catalog_hash",
        lambda d: catalog_hash_of({"soaps.yaml": "a: 2\n"}),
    )
    result = run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=fake_runner_ok,
        months=("2026-10", "2026-09"),
        all_months=("2026-10", "2016-05"),
    )
    assert result.catchup_ran is True  # hash differs from stored -> catch-up fires


def catalog_hash_of(files: dict) -> str:
    import hashlib

    digest = hashlib.sha256()
    for rel in sorted(files):
        fhash = hashlib.sha256(files[rel].encode()).hexdigest()
        digest.update(f"{rel}:{fhash}\n".encode())
    return digest.hexdigest()


def test_code_only_pull_yields_identical_hash_no_catchup(tmp_path):
    repo, data, bundle = setup_dirs(tmp_path)
    # First night: sync runs, hash saved over the synced volume
    from sotd.pipeline_supervisor.catalog_hash import catalog_hash

    run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=fake_runner_ok,
        months=("2026-10", "2026-09"),
        all_months=("2026-10", "2016-05"),
    )
    stored = (data / ".catalog_hash").read_text()
    # Code-only pull (no catalog change in /app/data): hash is identical
    run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=fake_runner_ok,
        months=("2026-10", "2026-09"),
        all_months=("2026-10", "2016-05"),
    )
    assert (data / ".catalog_hash").read_text() == stored
    assert catalog_hash(data) == stored


def test_hash_not_saved_on_catchup_failure(tmp_path, monkeypatch):
    repo, data, bundle = setup_dirs(tmp_path)

    def runner(cmd, **kw):
        # fail the all-months pass (identified by --range in cmd)
        if "--range" in cmd:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="boom")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("sotd.pipeline_supervisor.loop.catalog_hash", lambda d: "h1")
    result = run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=runner,
        months=("2026-10", "2026-09"),
        all_months=("2026-10", "2016-05"),
    )
    assert result.catchup_ran is True
    assert result.catchup_ok is False
    assert not (data / ".catalog_hash").exists()


def test_hash_saved_after_successful_catchup(tmp_path, monkeypatch):
    repo, data, bundle = setup_dirs(tmp_path)
    monkeypatch.setattr("sotd.pipeline_supervisor.loop.catalog_hash", lambda d: "h1")
    result = run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=fake_runner_ok,
        months=("2026-10", "2026-09"),
        all_months=("2026-10", "2016-05"),
    )
    assert result.catchup_ran is True and result.catchup_ok is True
    assert (data / ".catalog_hash").read_text() == "h1"


def test_supervisor_survives_phase_crash(tmp_path, monkeypatch):
    repo, data, bundle = setup_dirs(tmp_path)

    def runner(cmd, **kw):
        if cmd[:3] == ["git", "-C", str(repo)]:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        raise RuntimeError("subprocess exploded")  # first phase command

    monkeypatch.setattr("sotd.pipeline_supervisor.loop.catalog_hash", lambda d: "h1")
    result = run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=runner,
        months=("2026-10", "2026-09"),
        all_months=("2026-10", "2016-05"),
    )
    assert result.published is False
    assert result.phases["pull"] is True
    assert result.phases["fetch"] is False
    assert result.months_processed == 0
    assert result.catchup_ran is True  # drift branch still runs (per-brief order)
    assert result.catchup_ok is False  # catch-up crashes too -> hash not saved
    assert not (data / ".catalog_hash").exists()


def test_any_month_failure_masks_fetch_label(tmp_path, monkeypatch):
    """A failed month must not be overwritten by a later successful month."""
    repo, data, bundle = setup_dirs(tmp_path)
    (data / ".catalog_hash").write_text("h1")
    monkeypatch.setattr("sotd.pipeline_supervisor.loop.catalog_hash", lambda d: "h1")

    def runner(cmd, **kw):
        if "--month" in cmd and cmd[cmd.index("--month") + 1] == "2026-10":
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="boom")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    result = run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=runner,
        months=("2026-10", "2026-09"),
        all_months=("2026-10", "2026-05"),
    )
    assert result.phases["fetch"] is False  # any-failure across months
    assert result.months_processed == 0  # not all months succeeded
    assert result.phases["publish"] is False  # nothing published on a failed night


def test_sync_match_inputs_scopes_to_match_consumed_set(tmp_path: Path):
    src = tmp_path / "appdata"
    dst = tmp_path / "data"
    src.mkdir()
    dst.mkdir()
    (src / "soaps.yaml").write_text("a: 1\n")
    (src / "blades.yaml").write_text("b: 1\n")
    (src / "correct_matches").mkdir()
    (src / "correct_matches" / "razor.yaml").write_text("r: [x]\n")
    (src / "thread_overrides.yaml").write_text("include: {}\n")
    # NOT in the sync set: aggregated output, wsdb, backups
    (src / "aggregated").mkdir()
    (src / "aggregated" / "2026-10.json").write_text("{}")
    (src / "wsdb").mkdir()
    (src / "wsdb" / "software.json").write_text("{}")
    (src / "razors.yaml.backup").write_text("junk\n")
    copied = sync_match_inputs(src, dst)
    assert copied == 4
    assert (dst / "soaps.yaml").read_text() == "a: 1\n"
    assert (dst / "correct_matches" / "razor.yaml").exists()
    assert not (dst / "aggregated").exists()
    assert not (dst / "wsdb").exists()
    assert not (dst / "razors.yaml.backup").exists()


def test_sync_match_inputs_creates_dirs_and_skips_absent(tmp_path: Path):
    src = tmp_path / "appdata"
    dst = tmp_path / "data"
    src.mkdir()
    dst.mkdir()
    (src / "correct_matches").mkdir()
    (src / "correct_matches" / "soap.yaml").write_text("m: [x]\n")
    assert sync_match_inputs(src, dst) == 1
    assert (dst / "correct_matches" / "soap.yaml").exists()
    # Patterns with no source file are simply skipped (volume may hold more)
    assert not (dst / "soaps.yaml").exists()


def test_sync_match_inputs_deletes_upstream_deleted_files(tmp_path: Path):
    src = tmp_path / "appdata"
    dst = tmp_path / "data"
    (src / "correct_matches").mkdir(parents=True)
    (dst / "correct_matches").mkdir(parents=True)
    (src / "soaps.yaml").write_text("a: 1\n")
    (src / "correct_matches" / "razor.yaml").write_text("r: [x]\n")
    # Deleted/renamed upstream since the last sync: still on the volume.
    (dst / "handles.yaml").write_text("old: 1\n")
    (dst / "correct_matches" / "deleted.yaml").write_text("old: [x]\n")
    # Volume-local files outside the synced set are never touched.
    (dst / "volume_local.json").write_text("{}")
    (dst / "aggregated").mkdir()
    (dst / "aggregated" / "2026-10.json").write_text("{}")
    assert sync_match_inputs(src, dst) == 2
    assert (dst / "soaps.yaml").exists()
    assert (dst / "correct_matches" / "razor.yaml").exists()
    assert not (dst / "handles.yaml").exists()
    assert not (dst / "correct_matches" / "deleted.yaml").exists()
    assert (dst / "volume_local.json").exists()
    assert (dst / "aggregated" / "2026-10.json").exists()


def test_sync_match_inputs_missing_source_raises_without_deleting(tmp_path: Path):
    import pytest

    dst = tmp_path / "data"
    dst.mkdir()
    (dst / "soaps.yaml").write_text("a: 1\n")
    with pytest.raises(FileNotFoundError):
        sync_match_inputs(tmp_path / "no-such-dir", dst)
    # A missing checkout must not read as "everything deleted upstream".
    assert (dst / "soaps.yaml").exists()


def test_once_flag_exists():
    import inspect

    from sotd.pipeline_supervisor import loop

    assert "once" in inspect.getsource(loop.main)


def test_once_mode_skips_metrics_server(monkeypatch):
    """--once must not bind the metrics port (owned by the running loop)."""
    import inspect

    from sotd.pipeline_supervisor import loop

    src = inspect.getsource(loop.main)
    assert "start_metrics_server" in src
    # the call is guarded by the once check
    assert "if not args.once:" in src


def test_git_pull_failure_skips_run(tmp_path, monkeypatch):
    repo, data, bundle = setup_dirs(tmp_path)

    def runner(cmd, **kw):
        if cmd[:3] == ["git", "-C", str(repo)]:
            return subprocess.CompletedProcess(cmd, 128, stdout="", stderr="network down")
        raise AssertionError("pipeline must not run after pull failure")

    monkeypatch.setattr("sotd.pipeline_supervisor.loop.catalog_hash", lambda d: "h1")
    result = run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=runner,
        months=("2026-10", "2026-09"),
        all_months=("2026-10", "2016-05"),
    )
    assert result.published is False
    assert result.phases["pull"] is False


def test_git_pull_failure_persists_metrics_state(tmp_path, monkeypatch):
    """The pull-failure early return must persist metrics state like the
    completed-night path does, or the recorded failure (consecutive_failures,
    the alertable signal) is lost if the supervisor restarts."""
    repo, data, bundle = setup_dirs(tmp_path)
    persisted = []
    monkeypatch.setattr(
        "sotd.pipeline_supervisor.loop.persist_metrics_state",
        lambda *a, **kw: persisted.append(True),
    )

    def runner(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 128, stdout="", stderr="network down")

    result = run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=runner,
        months=("2026-10",),
        all_months=("2026-10", "2016-05"),
    )
    assert result.phases["pull"] is False
    assert persisted == [True]


# --- phase-duration metrics ---------------------------------------------------


def _clear_phase_gauges():
    phase_duration_seconds.clear()
    run_duration_seconds._value.set(0.0)


def test_phase_durations_set_from_monthly_and_catchup(tmp_path, monkeypatch):
    repo, data, bundle = setup_dirs(tmp_path)
    monkeypatch.setattr("sotd.pipeline_supervisor.loop.catalog_hash", lambda d: "h1")
    _clear_phase_gauges()

    def runner(cmd, **kw):
        out = CATCHUP_STDOUT if "--range" in cmd else PHASE_STDOUT
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

    run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=runner,
        months=("2026-10", "2026-09"),
        all_months=("2026-10", "2016-05"),
    )
    # monthly runs emit scope="monthly"; catch-up run emits scope="catchup"
    monthly_fetch = phase_duration_seconds.labels(phase="fetch", scope="monthly")
    assert monthly_fetch._value.get() == pytest.approx(12.34)
    # catch-up's match overwrites the monthly match value on its own label set
    monthly_match = phase_duration_seconds.labels(phase="match", scope="monthly")
    catchup_match = phase_duration_seconds.labels(phase="match", scope="catchup")
    assert monthly_match._value.get() == pytest.approx(3.21)
    assert catchup_match._value.get() == pytest.approx(9.00)
    assert phase_duration_seconds.labels(phase="enrich", scope="catchup")._value.get() == (
        pytest.approx(5.00)
    )
    assert phase_duration_seconds.labels(phase="aggregate", scope="catchup")._value.get() == (
        pytest.approx(4.00)
    )
    assert run_duration_seconds._value.get() > 0


def test_phase_durations_skipped_when_no_phase_lines(tmp_path, monkeypatch, caplog):
    repo, data, bundle = setup_dirs(tmp_path)
    (data / ".catalog_hash").write_text("h1")  # no catch-up branch
    monkeypatch.setattr("sotd.pipeline_supervisor.loop.catalog_hash", lambda d: "h1")
    _clear_phase_gauges()
    phase_duration_seconds.labels(phase="fetch", scope="monthly").set(99.0)  # sentinel

    def runner(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 0, stdout="nothing parseable here", stderr="")

    with caplog.at_level("WARNING", logger="sotd.pipeline_supervisor.loop"):
        run_nightly(
            repo_dir=repo,
            data_dir=data,
            bundle_dir=bundle,
            runner=runner,
            months=("2026-10", "2026-09"),
            all_months=("2026-10", "2016-05"),
        )
    got = phase_duration_seconds.labels(phase="fetch", scope="monthly")._value.get()
    assert got == 99.0
    assert any("phase" in r.message.lower() for r in caplog.records)


# --- run-outcome and publish metrics ------------------------------------------


def test_publish_freshness_gauge_set_on_success(tmp_path, monkeypatch):
    repo, data, bundle = setup_dirs(tmp_path)
    (data / ".catalog_hash").write_text("h1")
    monkeypatch.setattr("sotd.pipeline_supervisor.loop.catalog_hash", lambda d: "h1")
    from sotd.pipeline_supervisor.metrics import publish_last_success

    before = publish_last_success._value.get()
    run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=fake_runner_ok,
        months=("2026-10", "2026-09"),
        all_months=("2026-10", "2026-05"),
    )
    assert publish_last_success._value.get() > before


def test_publish_failures_counter_increments_on_publish_failure(tmp_path, monkeypatch):
    repo, data, bundle = setup_dirs(tmp_path)
    (data / ".catalog_hash").write_text("h1")
    monkeypatch.setattr("sotd.pipeline_supervisor.loop.catalog_hash", lambda d: "h1")
    # Remove a required bundle slice so the verifier fails the publish.
    (data / "aggregated" / "product_usage" / "2026-10.json").unlink()
    from sotd.pipeline_supervisor.metrics import publish_failures_total

    before = publish_failures_total._value.get()
    result = run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=fake_runner_ok,
        months=("2026-10", "2026-09"),
        all_months=("2026-10", "2026-05"),
    )
    assert result.published is False
    assert publish_failures_total._value.get() == before + 1


def test_runs_total_and_consecutive_failures(tmp_path, monkeypatch):
    repo, data, bundle = setup_dirs(tmp_path)
    (data / ".catalog_hash").write_text("h1")
    monkeypatch.setattr("sotd.pipeline_supervisor.loop.catalog_hash", lambda d: "h1")
    from sotd.pipeline_supervisor.metrics import consecutive_failures, runs_total

    run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=fake_runner_ok,
        months=("2026-10", "2026-09"),
        all_months=("2026-10", "2026-05"),
    )
    ok_runs = runs_total._metrics.get(("ok",), None)
    assert ok_runs is not None and ok_runs._value.get() >= 1
    assert consecutive_failures._value.get() == 0

    # A failing night (bad git pull) increments consecutive failures.
    def failing_pull(cmd, **kw):
        if cmd[:2] == ["git", "-C"]:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="boom")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=failing_pull,
        months=("2026-10", "2026-09"),
        all_months=("2026-10", "2026-05"),
    )
    assert consecutive_failures._value.get() == 1
    failed_runs = runs_total._metrics.get(("failed",), None)
    assert failed_runs is not None and failed_runs._value.get() >= 1


def test_consecutive_failures_reset_by_success(tmp_path, monkeypatch):
    repo, data, bundle = setup_dirs(tmp_path)
    (data / ".catalog_hash").write_text("h1")
    monkeypatch.setattr("sotd.pipeline_supervisor.loop.catalog_hash", lambda d: "h1")
    from sotd.pipeline_supervisor.metrics import consecutive_failures

    consecutive_failures.set(3)  # simulate prior failures
    run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=fake_runner_ok,
        months=("2026-10", "2026-09"),
        all_months=("2026-10", "2026-05"),
    )
    assert consecutive_failures._value.get() == 0


def test_phase_records_set_from_stdout(tmp_path, monkeypatch):
    repo, data, bundle = setup_dirs(tmp_path)
    (data / ".catalog_hash").write_text("h1")
    monkeypatch.setattr("sotd.pipeline_supervisor.loop.catalog_hash", lambda d: "h1")
    from sotd.pipeline_supervisor.metrics import phase_records

    records = {"fetch": 1234, "enrich": 900}
    lines = [
        f"  Phase {i + 1} ({p}):   1.00s OK" + (f" | {c:,} records" if p in records else "")
        for i, (p, c) in enumerate(records.items())
    ]
    lines.append("  Phase 6 (aggregate):   2.00s OK")
    stdout = "Phase Breakdown:\n" + "\n".join(lines) + "\n"
    (data / "aggregated" / "annual").mkdir(exist_ok=True)

    def runner_with_stdout(cmd, **kw):
        if cmd[:3] == ["python", "run.py", "--month"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=runner_with_stdout,
        months=("2026-10", "2026-09"),
        all_months=("2026-10", "2026-05"),
    )
    for phase, count in records.items():
        assert phase_records.labels(phase=phase, scope="monthly")._value.get() == count


def test_once_mode_runs_past_gauge_import(tmp_path, monkeypatch):
    """Regression: --once crashed with UnboundLocalError on next_run_timestamp
    (lazy import inside the metrics-server branch; the set ran in both modes).
    Runs the real main() with --once: hardcoded /data,/app,/bundle dirs are
    monkeypatched, git pull fails fast (no repo), and main must survive one
    full cycle — through next_run_timestamp.set, the failed pull, and the
    --once break — without an UnboundLocalError."""
    import sotd.pipeline_supervisor.loop as loop_mod

    data = tmp_path / "data"
    data.mkdir()
    (data / "enriched").mkdir()
    repo = tmp_path / "repo"
    repo.mkdir()  # not a git repo: pull fails fast, run_nightly returns early
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    monkeypatch.setattr(
        "sotd.pipeline_supervisor.loop.Path",
        lambda p="": {"/data": data, "/app": repo, "/bundle": bundle}.get(p, Path(p)),
    )
    monkeypatch.setattr(
        loop_mod,
        "_current_and_prior",
        lambda dt: ("2026-10", "2026-09"),
    )
    monkeypatch.setattr(loop_mod, "_all_months", lambda d: ("2026-10", "2026-10"))
    monkeypatch.setattr("sys.argv", ["loop.py", "--once"])
    loop_mod.main()  # no exception = regression fixed


def test_run_nightly_serializes_concurrent_runs(tmp_path, monkeypatch):
    """A --once smoke run must not interleave with the nightly loop over the
    same data volume: the second run_nightly waits until the first finishes."""
    import threading

    repo, data, bundle = setup_dirs(tmp_path)
    (data / ".catalog_hash").write_text("h1")
    monkeypatch.setattr("sotd.pipeline_supervisor.loop.catalog_hash", lambda d: "h1")
    entered = []
    first_inside = threading.Event()
    release_first = threading.Event()

    def runner(cmd, **kw):
        if cmd[:1] == ["git"]:
            entered.append(threading.current_thread().name)
            if len(entered) == 1:
                first_inside.set()
                assert release_first.wait(timeout=5)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    kwargs = dict(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=runner,
        months=("2026-10",),
        all_months=("2026-10", "2026-10"),
    )
    first = threading.Thread(target=run_nightly, kwargs=kwargs, name="first")
    second = threading.Thread(target=run_nightly, kwargs=kwargs, name="second")
    first.start()
    assert first_inside.wait(timeout=5)
    second.start()
    second.join(timeout=0.3)
    assert entered == ["first"]  # second still waiting on the lock
    release_first.set()
    first.join(timeout=5)
    second.join(timeout=5)
    assert entered == ["first", "second"]


def test_seconds_until_fall_back_wakes_at_scheduled_hour():
    """Regression: wall-clock subtraction slept an hour short on the
    fall-back night, waking the loop at 01:00 CST instead of 02:00."""
    from datetime import datetime

    from sotd.pipeline_supervisor.loop import TZ, _next_day, _seconds_until

    now = datetime(2026, 10, 31, 3, 0, tzinfo=TZ)  # day before fall-back
    target = _next_day(now.replace(hour=2, minute=0, second=0, microsecond=0))
    assert _seconds_until(now, target) == 24 * 3600
    wake = datetime.fromtimestamp(now.timestamp() + _seconds_until(now, target), TZ)
    assert (wake.day, wake.hour) == (1, 2)


def test_seconds_until_spring_forward_and_normal_night():
    from datetime import datetime

    from sotd.pipeline_supervisor.loop import TZ, _next_day, _seconds_until

    # Spring-forward: 02:00 does not exist; the target instant is 03:00 CDT,
    # 23 absolute hours after 03:00 CST the previous day.
    now = datetime(2026, 3, 7, 3, 0, tzinfo=TZ)
    target = _next_day(now.replace(hour=2, minute=0, second=0, microsecond=0))
    assert _seconds_until(now, target) == 23 * 3600

    now = datetime(2026, 12, 9, 3, 0, tzinfo=TZ)
    target = _next_day(now.replace(hour=2, minute=0, second=0, microsecond=0))
    assert _seconds_until(now, target) == 23 * 3600


def test_seconds_until_past_target_clamps_to_zero():
    from datetime import datetime

    from sotd.pipeline_supervisor.loop import TZ, _seconds_until

    now = datetime(2026, 12, 9, 3, 0, tzinfo=TZ)
    target = datetime(2026, 12, 9, 2, 0, tzinfo=TZ)
    assert _seconds_until(now, target) == 0.0


def test_sync_failure_records_failed_run_and_persists(tmp_path, monkeypatch):
    """A sync_match_inputs raise must abort the night as a recorded failed
    run (runs_total/consecutive_failures + persisted state), not propagate
    as an unrecorded crash that leaves the alertable signal at 0."""
    repo, data, bundle = setup_dirs(tmp_path)
    from sotd.pipeline_supervisor.metrics import consecutive_failures, runs_total

    def boom(src, dst):
        raise OSError("volume read-only")

    monkeypatch.setattr("sotd.pipeline_supervisor.loop.sync_match_inputs", boom)
    persist_calls = []
    monkeypatch.setattr(
        "sotd.pipeline_supervisor.loop.persist_metrics_state",
        lambda: persist_calls.append(1),
    )
    consecutive_failures.set(0)
    failed_before = runs_total._metrics.get(("failed",), None)
    before = failed_before._value.get() if failed_before is not None else 0

    def runner(cmd, **kw):
        if cmd[:2] == ["git", "-C"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        raise AssertionError("pipeline must not run after sync failure")

    result = run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=runner,
        months=("2026-10", "2026-09"),
        all_months=("2026-10", "2016-05"),
    )
    assert result.phases["pull"] is True
    assert result.phases["sync"] is False
    assert result.published is False
    assert consecutive_failures._value.get() == 1
    assert runs_total._metrics[("failed",)]._value.get() == before + 1
    assert persist_calls == [1]


def test_once_mode_keeps_saved_metrics_state(tmp_path, monkeypatch):
    """A --once run is a fresh process with zeroed gauges: it must load the
    saved state first, or its own persist wipes the history with zeros."""
    import json

    import sotd.pipeline_supervisor.loop as loop_mod
    from sotd.pipeline_supervisor import metrics

    data = tmp_path / "data"
    (data / "enriched").mkdir(parents=True)
    state = data / ".metrics_state.json"
    state.write_text(json.dumps({"publish_last_success": 123.0, "runs_ok": 7}))
    monkeypatch.setenv("SOTD_METRICS_STATE", str(state))
    metrics.publish_last_success.set(0)
    metrics.runs_total.labels(outcome="ok")._value.set(0)
    monkeypatch.setattr(
        "sotd.pipeline_supervisor.loop.Path",
        lambda p="": {"/data": data, "/app": tmp_path, "/bundle": tmp_path}.get(p, Path(p)),
    )
    monkeypatch.setattr(loop_mod, "_current_and_prior", lambda dt: ("2026-10",))
    monkeypatch.setattr(loop_mod, "_all_months", lambda d: ("2026-10", "2026-10"))
    monkeypatch.setattr("sys.argv", ["loop.py", "--once"])

    loop_mod.main()  # tmp_path is not a git repo: the pull fails

    saved = json.loads(state.read_text())
    assert saved["publish_last_success"] == 123.0
    assert saved["runs_ok"] == 7


def _catchup_run(tmp_path, monkeypatch, fail_on=None):
    """Run one night with a changed catalog hash; return (result, data, commands).

    fail_on: a command argument ("extract:aggregate", "--annual") that exits 1.
    """
    repo, data, bundle = setup_dirs(tmp_path)
    (data / ".catalog_hash").write_text("old")
    monkeypatch.setattr("sotd.pipeline_supervisor.loop.catalog_hash", lambda d: "new")
    commands = []
    monkeypatch.setattr(
        "sotd.pipeline_supervisor.loop.publish_bundle",
        lambda *a: commands.append(["publish"]) or True,
    )

    def runner(cmd, **kw):
        commands.append(cmd)
        code = 1 if fail_on in cmd else 0
        return subprocess.CompletedProcess(cmd, code, stdout="", stderr="boom")

    result = run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=runner,
        months=("2026-10",),
        all_months=("2016-05", "2026-10"),
    )
    return result, data, commands


def test_catchup_reruns_from_extract_then_rebuilds_annual(tmp_path, monkeypatch):
    """extract_overrides.yaml triggers the catch-up, so it must start at
    extract; annual files are rebuilt from the new months before publishing."""
    result, data, commands = _catchup_run(tmp_path, monkeypatch)

    history = ["python", "run.py", "--range", "2016-05:2026-10", "--force", "extract:aggregate"]
    annual = ["python", "run.py", "aggregate", "--range", "2016:2026", "--annual", "--force"]
    start = commands.index(history)
    assert commands[start + 1] == annual
    assert commands[start + 2] == ["publish"]  # only after both
    assert result.catchup_ok is True
    assert (data / ".catalog_hash").read_text() == "new"


def test_annual_failure_leaves_catchup_to_retry(tmp_path, monkeypatch):
    result, data, commands = _catchup_run(tmp_path, monkeypatch, fail_on="--annual")

    assert result.catchup_ok is False
    assert (data / ".catalog_hash").read_text() == "old"
    after_annual = commands[next(i for i, c in enumerate(commands) if "--annual" in c) + 1 :]
    assert ["publish"] not in after_annual


@pytest.mark.parametrize("fail_on", ["extract:aggregate", "--annual"])
def test_failed_catchup_counts_as_a_failed_run(tmp_path, monkeypatch, fail_on):
    """Monthly phases and publish succeed; the catch-up alone must still move
    consecutive_failures, or a catch-up broken every night never alerts."""
    from sotd.pipeline_supervisor.metrics import consecutive_failures, runs_total

    consecutive_failures.set(0)
    failed_before = runs_total.labels(outcome="failed")._value.get()

    result, _, _ = _catchup_run(tmp_path, monkeypatch, fail_on=fail_on)

    assert result.phases["catchup"] is False
    assert consecutive_failures._value.get() == 1
    assert runs_total.labels(outcome="failed")._value.get() == failed_before + 1


STORES = ["python", "run.py", "stores", "--force"]


def _stores_night(tmp_path, monkeypatch, runner):
    repo, data, bundle = setup_dirs(tmp_path)
    (data / ".catalog_hash").write_text("h1")
    monkeypatch.setattr("sotd.pipeline_supervisor.loop.catalog_hash", lambda d: "h1")
    return run_nightly(
        repo_dir=repo,
        data_dir=data,
        bundle_dir=bundle,
        runner=runner,
        months=("2026-10",),
        all_months=("2026-05", "2026-10"),
    )


def _runner(calls, failing=()):
    def runner(cmd, **kw):
        calls.append(cmd)
        code = 1 if any(word in cmd for word in failing) else 0
        return subprocess.CompletedProcess(cmd, code, stdout="", stderr="")

    return runner


def _stores_status():
    return last_run_status.labels(phase="stores")._value.get()


def test_stores_runs_last_with_force(tmp_path, monkeypatch):
    calls = []
    _stores_night(tmp_path, monkeypatch, _runner(calls))
    assert calls[-1] == STORES
    assert calls.count(STORES) == 1
    assert _stores_status() == 1


def test_stores_failure_does_not_change_run_outcome(tmp_path, monkeypatch):
    result = _stores_night(tmp_path, monkeypatch, _runner([], failing=("stores",)))
    assert _stores_status() == 0
    assert "stores" not in result.phases
    assert consecutive_failures._value.get() == 0


def test_stores_runs_even_when_pipeline_failed(tmp_path, monkeypatch):
    calls = []
    result = _stores_night(tmp_path, monkeypatch, _runner(calls, failing=("pull",)))
    assert result.phases == {"pull": False}
    assert calls[-1] == STORES


def test_metrics_persisted_before_stores_starts(tmp_path, monkeypatch):
    events = []
    monkeypatch.setattr(
        "sotd.pipeline_supervisor.loop.persist_metrics_state", lambda: events.append("persist")
    )

    def runner(cmd, **kw):
        if cmd == STORES:
            events.append("stores")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    _stores_night(tmp_path, monkeypatch, runner)
    assert events == ["persist", "stores"]


def test_stores_has_a_timeout_above_its_own_limit(tmp_path, monkeypatch):
    timeouts = []

    def runner(cmd, **kw):
        if cmd == STORES:
            timeouts.append(kw.get("timeout"))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    _stores_night(tmp_path, monkeypatch, runner)
    assert timeouts == [7 * 3600]


def test_stores_timeout_is_a_failed_step_not_a_crash(tmp_path, monkeypatch):
    def runner(cmd, **kw):
        if cmd == STORES:
            raise subprocess.TimeoutExpired(cmd, 1)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    _stores_night(tmp_path, monkeypatch, runner)
    assert _stores_status() == 0
