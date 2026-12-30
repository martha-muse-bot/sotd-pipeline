# Store Feeds Index Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A nightly-updated local index of store product feeds that confirms new soaps without a web search.

**Architecture:** New package `sotd/store_feeds/` owns downloading, a SQLite index, matching and freshness. `run.py stores` updates it, the supervisor calls that nightly, and lookups refresh a stale copy before answering.

**Tech Stack:** Python 3.14, `sqlite3`, `requests` (already a dependency), pytest. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-29-store-feeds-design.md`

## Global Constraints

- Public repo: no private hostname, address, user or path in code, tests, docs or commits. Use `user@host:/path/latest.db`.
- Setting name: `SOTD_STORE_FEEDS_REMOTE`; environment first, then repo-root `.env`.
- Never write `data/soaps.yaml` or `data/correct_matches/`.
- The index is optional for `propose-soaps`: no `.env`, `rsync`, snapshot or index may ever stop it.
- Tests make no network calls; inject `get`, `run` and `now`.
- 100-char lines; `ruff` and `pyright` clean. Commit after each task with the repo's attribution line.
- Index files live in `<data-dir>/store_feeds/` (gitignored): `work.db` (being updated), `latest.db` (what lookups read).

## Changes during the build

- Downloads run the `curl` program, 4 at a time; Python HTTP clients are refused. No new package.
- `begin_run` / `stores_done_since` are replaced by `last_refreshed() -> dict[str, datetime]`: oldest first, 6-hour limit.
- `FeedIndex.merge_history(other: Path) -> None` merges a snapshot instead of replacing the index.
- A lookup's own update of a stale index stops after 5 minutes and skips stores read in the last 24 hours.
- A brand also matches when the store's hostname starts with it, only if the listing has no vendor.
- `Match.is_exact_scent` is false when the title has other name words next to the scent; exact ones rank first.
- Task 7: a listing that is gone now still counts as proof, with its last-seen date.

## Review Focus

1. A short page in mid-feed must not end the download (Task 2).
2. A failed store must not make its products look discontinued (Task 1).
3. A forced nightly run after a crash must resume, not start over (Task 3).
4. A truncated or corrupt copied snapshot must not replace a good local index (Task 4).
5. A fresh clone with no `.env`, `rsync` or index must still propose soaps, with no surprise download (Tasks 4, 5, 7).
6. Accents, `&`/`and`, apostrophes and short scent names must match correctly without cross-brand hits (Task 5).

---

### Task 1: Index database

**Files:** Create `sotd/store_feeds/__init__.py`, `sotd/store_feeds/db.py`; modify `.gitignore` (add `data/store_feeds/`); test `tests/store_feeds/test_db.py`

**Produces:**
- `Product(handle, title, vendor, product_type, created_at, image_url)`: frozen dataclass, all `str`
- `Listing(store, product: Product, first_seen: str, last_seen: str, gone: bool)` with property `url`
- `class FeedIndex(path: Path)`: context manager
  - `save_store(host: str, products: list[Product], *, error: str | None, now: datetime) -> None`: one transaction; `error=None` means complete
  - `begin_run(now: datetime) -> datetime`: returns the run's start; reuses an unfinished run under 12 h old
  - `stores_done_since(start: datetime) -> set[str]`: complete stores only
  - `finish_run(now: datetime) -> None`, `finished_at() -> datetime | None`
  - `incomplete_stores() -> dict[str, str]`, `listings() -> Iterator[Listing]`
- `publish(work: Path, latest: Path) -> None`: SQLite backup to a temp file, then `os.replace`

- [ ] **Step 1: Write failing tests** (`D1`/`D2` are UTC datetimes a day apart)

```python
def test_resave_keeps_first_seen_and_moves_last_seen(index):
    index.save_store("a.com", [SOAP], error=None, now=D1)
    index.save_store("a.com", [SOAP], error=None, now=D2)
    [row] = index.listings()
    assert (row.first_seen[:10], row.last_seen[:10], row.gone) == ("2026-12-01", "2026-12-02", False)

def test_missing_after_complete_download_is_gone_but_kept(index):
    index.save_store("a.com", [SOAP], error=None, now=D1)
    index.save_store("a.com", [], error=None, now=D2)
    assert [r.gone for r in index.listings()] == [True]

def test_missing_after_failed_download_is_not_gone(index):
    index.save_store("a.com", [SOAP], error=None, now=D1)
    index.save_store("a.com", [], error="page 9: HTTP 500", now=D2)
    assert [r.gone for r in index.listings()] == [False]
    assert index.incomplete_stores() == {"a.com": "page 9: HTTP 500"}

def test_begin_run_resumes_recent_unfinished_run(index):
    assert index.begin_run(D1) == index.begin_run(D1 + timedelta(hours=2)) == D1
    assert index.begin_run(D1 + timedelta(hours=13)) == D1 + timedelta(hours=13)
```

Also `test_begin_run_after_finish_starts_new_run`, `test_publish_replaces_latest_atomically` (`latest.db` opens and has the row; no temp file remains), and `test_listing_url` (`https://a.com/products/<handle>`).

- [ ] **Step 2:** `PYTHONPATH=. uv run pytest tests/store_feeds/test_db.py -q`; expect import errors
- [ ] **Step 3:** Implement. `gone` = `last_seen` earlier than the store's last *complete* download.
- [ ] **Step 4:** Rerun; expect all pass
- [ ] **Step 5:** Commit `feat(store-feeds): add product index`

### Task 2: Feed download

**Files:** Create `sotd/store_feeds/client.py`; test `tests/store_feeds/test_client.py`

**Consumes:** `Product`
**Produces:** `FeedResult(products: list[Product], error: str | None)`; `download(host: str, *, get=requests.get, sleep=time.sleep, max_pages: int = 100) -> FeedResult`

- [ ] **Step 1: Write failing tests** with a fake `get` that serves a list of pages

```python
def test_short_page_does_not_end_download():
    r = download("a.com", get=pages(250, 12, 30, 0), sleep=no_sleep)
    assert (len(r.products), r.error) == (292, None)

def test_failed_page_is_retried():
    r = download("a.com", get=pages(250, 500, 40, 0, failures={2: 2}), sleep=no_sleep)
    assert r.error is None

def test_persistent_failure_keeps_products_and_reports_error():
    r = download("a.com", get=pages(250, failures={2: 99}), sleep=no_sleep)
    assert len(r.products) == 250 and r.error == "page 2: HTTP 500"
```

Also: page limit reached gives `error="page limit 100 reached"`; HTML with status 200 gives `error="page 1: not a product feed"`; a timeout exception is retried, then reported; duplicate handles across pages are kept once; missing `images` gives `image_url=""`.

- [ ] **Step 2:** Run; expect failure
- [ ] **Step 3:** Implement: `https://{host}/products.json?limit=250&page=N`, 30 s timeout, generic User-Agent `sotd-store-feeds`, three attempts per page waiting 2, 4 s, 0.4 s between pages. Convert each page to `Product` immediately; raw pages can be 10 MB.
- [ ] **Step 4:** Rerun; expect pass
- [ ] **Step 5:** Commit `feat(store-feeds): download store feeds`

### Task 3: `run.py stores`

**Files:** Create `sotd/store_feeds/hosts.py`, `sotd/store_feeds/run.py`, `data/store_feed_hosts.txt`; modify `run.py` (`run_phase`, `get_phase_range`, help text); test `tests/store_feeds/test_run.py`, `tests/test_run_phase_range.py`

**Consumes:** Tasks 1 and 2
**Produces:**
- `load_hosts(path: Path = HOSTS_FILE) -> list[str]`; `add_hosts(hosts: Iterable[str], path: Path = HOSTS_FILE) -> list[str]` (returns those added; file stays sorted and unique). `HOSTS_FILE` resolves from the repo, as `sotd/utils/competition_tags.py` does.
- `update(data_dir: Path, *, force: bool, hosts=None, download=download, now=utcnow) -> bool`: True when a run finished or was not needed; False when no store completed
- `main(argv: Sequence[str] | None = None) -> int`: `--force`, `--data-dir`, `--debug`

- [ ] **Step 1: Write failing tests**
  - `test_skips_when_finished_under_24h_ago`: `download` not called
  - `test_force_runs_when_fresh`
  - `test_forced_rerun_after_crash_skips_completed_stores`: `download` raises `KeyboardInterrupt` on store 2 of 3; the second forced call downloads only stores 2 and 3
  - `test_one_failing_store_does_not_fail_run`: returns True; `latest.db` published; the store is listed incomplete
  - `test_all_stores_failing_returns_false_and_keeps_latest`: `latest.db` bytes unchanged
  - `test_work_db_seeded_from_newer_latest`: history in a copied `latest.db` survives a local update
  - `test_stores_is_single_phase_only` in `test_run_phase_range.py`: `get_phase_range("stores") == ["stores"]`, and it is in no range, including `fetch_json:`
  - `test_run_phase_passes_only_supported_args_to_stores`: `--month 2026-12` is dropped; `--force`, `--debug` and `--data-dir` pass
- [ ] **Step 2:** Run; expect failure
- [ ] **Step 3:** Implement. 16 worker threads download; the main thread does all database writes. Stream output live, as `community` does. After each store print `[done/total] host: N products, elapsed, ETA`; finish with a list of incomplete stores and reasons.
- [ ] **Step 4:** Seed `data/store_feed_hosts.txt` with every host that returned a feed in the 2026-12-29 test
- [ ] **Step 5:** Rerun tests; expect pass. Commit `feat(store-feeds): add stores step to run.py`

### Task 4: Freshness and private snapshot copy

**Files:** Create `sotd/store_feeds/freshness.py`; test `tests/store_feeds/test_freshness.py`

**Consumes:** `FeedIndex`, `update`
**Produces:** `remote_source(env=os.environ, env_file: Path = REPO_ROOT / ".env") -> str | None`; `ensure_fresh(data_dir: Path, *, now=utcnow, run=subprocess.run, update=update) -> Path` (returns `latest.db`; raises `FileNotFoundError` if none can be obtained)

- [ ] **Step 1: Write failing tests**
  - `test_fresh_index_makes_no_calls`
  - `test_stale_index_replaced_by_fresh_snapshot`: `update` not called
  - `test_stale_snapshot_falls_back_to_local_update`
  - `test_corrupt_snapshot_never_replaces_local_index`
  - `test_older_snapshot_never_replaces_newer_local_index`
  - `test_unset_remote_skips_copy`
  - `test_all_refreshes_fail_uses_old_index_and_reports_age`: stderr contains `store index is 3 days old`
  - `test_env_var_beats_env_file`; `test_missing_env_file_means_no_remote`
  - `test_missing_rsync_falls_back`: `run` raises `FileNotFoundError`; no traceback
  - `test_no_index_and_no_remote_does_not_download`: `update` not called; raises `FileNotFoundError` whose message names `python run.py stores`
  - `test_copy_failure_message_hides_remote`: the configured value appears in no log or output, even when the copy command's stderr includes it
- [ ] **Step 2:** Run; expect failure
- [ ] **Step 3:** Implement. Copy with `rsync -a --timeout=60 -e "ssh -o BatchMode=yes -o ConnectTimeout=10" SOURCE TEMP`; accept only if `PRAGMA quick_check` is `ok` and it finished later than the local one; then `os.replace`. Read just this one key from `.env`; do not load the file into the environment.
- [ ] **Step 4:** Rerun; expect pass
- [ ] **Step 5:** Commit `feat(store-feeds): keep the local index fresh`

### Task 5: Match and search commands

**Files:** Create `sotd/store_feeds/matching.py`, `sotd/store_feeds/cli.py`, `sotd/store_feeds/__main__.py`; test `tests/store_feeds/test_matching.py`, `tests/store_feeds/test_cli.py`

**Consumes:** `ensure_fresh`, `FeedIndex.listings`, `add_hosts`, `download`
**Produces:**
- `Match(listing: Listing, is_shave_soap: bool)`
- `class Matcher(listings: Iterable[Listing])` with `find(brand: str, scent: str) -> list[Match]`, best first: shaving soap, then still listed, then with an image, then newest
- `link_status(url: str, *, get=requests.get) -> Literal["ok", "gone", "unknown"]`: 404/410 is `gone`; 2xx is `ok`; everything else `unknown`
- CLI: `match --month YYYY-MM [--proposals] [--json] [--optional]`, `search TEXT`, `add-hosts --month YYYY-MM`

- [ ] **Step 1: Write failing tests.** `find` must match:

| Brand | Scent | Listing title (vendor) |
|---|---|---|
| `Little Sugar Soap Co.` | `Fougère aux Arcs` | `Little Sugar Soap Co. Fougere aux Arcs Shaving Soap 4oz` |
| `Hendrix Classics & Co` | `Urban Cowboy` | `Hendrix Classics and Co Urban Cowboy Shave Soap` |
| `MacDuff's Soap Company` | `Bad Santa` | `MacDuffs Soap Company Bad Santa` |
| `Stirling Soap Co.` | `Yue` | `Yue Shave Soap 3oz` (vendor `Stirling Soap Company`) |

and must not match:

| Brand | Scent | Listing title (vendor) |
|---|---|---|
| `Park Avenue` | `Classic` | `Parker Wood Shaving Soap Bowl Classic Mango` (`Parker`) |
| `Stirling Soap Co.` | `Yue` | `Yuengling Shave Soap` (`Stirling Soap Company`) |
| `Noble Otter` | `Barbershop` | `Eleven Barbershop Shaving Soap` (`Eleven`) |

  An aftershave, EdT or balm with the right name is returned with `is_shave_soap=False`. CLI tests: `match` reads candidates from `matched/YYYY-MM.json` soaps whose `match_type` is `brand` or `dash_split`, plus unmatched strings containing ` - `; other unmatched strings are listed as not checked. `--proposals` reads `proposed/YYYY-MM.json`. `link_status` for 403, 500 and a timeout is `unknown`. `add-hosts` adds only hosts whose first page is a feed. `match --optional --json` with no index, or any index error, exits 0 with `{"available": false, "matches": []}` on stdout and one line on stderr; without `--optional` it exits 1 with the same line.
- [ ] **Step 2:** Run; expect failure
- [ ] **Step 3:** Implement. Normalize with NFKD to ASCII, lowercase, `&` to `and`, apostrophes removed. The scent must appear as whole words in the title. The brand key (generic words such as `soap`, `co`, `company`, `shaving` removed) must match whole words at the start of the vendor or title.
- [ ] **Step 4:** Rerun; expect pass
- [ ] **Step 5:** Commit `feat(store-feeds): add match and search commands`

### Task 6: Nightly job

**Files:** Modify `sotd/pipeline_supervisor/loop.py` (`run_nightly`); test `tests/pipeline_supervisor/` (the existing loop test file)

**Consumes:** `python run.py stores --force`

- [ ] **Step 1: Write failing tests**
  - `test_stores_runs_last_with_force`
  - `test_stores_failure_does_not_change_run_outcome`: `consecutive_failures` stays 0, `last_run_status{phase="stores"}` is 0, and `RunResult.phases` has no `stores` key
  - `test_stores_runs_even_when_pipeline_failed`
  - `test_metrics_persisted_before_stores_starts`
- [ ] **Step 2:** Run; expect failure
- [ ] **Step 3:** Add `_run_stores(runner, repo_dir) -> None`, called from `run_nightly` after `_run_nightly_locked` returns, inside the lock
- [ ] **Step 4:** Run `tests/pipeline_supervisor`; expect all pass. Commit `feat(supervisor): update store feeds nightly`

### Task 7: Agent workflow and docs

**Files:** Modify `.claude/commands/propose-soaps.md`, `.claude/commands/validate-matches.md`, `CLAUDE.md`, `deploy/README.md`

- [ ] **Step 1:** `validate-matches` propose mode, soap field: run `python -m sotd.store_feeds match --month {MONTH} --json --optional` once and give agents the results. If `available` is false, continue exactly as today, with web search for every soap. A match with `is_shave_soap` true and link `ok` supplies `source_url` with no web search. Everything else is searched as today.
- [ ] **Step 2:** `propose-soaps`: after all months, and only if the index was available, run `add-hosts --month` for each and tell the operator if `data/store_feed_hosts.txt` changed, so they can commit it
- [ ] **Step 3:** Document the commands in `CLAUDE.md`, and `SOTD_STORE_FEEDS_REMOTE=user@host:/path/latest.db` in `deploy/README.md`. State in `propose-soaps.md` and `CLAUDE.md` that the index is optional, and what a fresh clone does need: `data/matched/{MONTH}.json`, which the pipeline creates.
- [ ] **Step 4:** Commit `docs(store-feeds): use the index when proposing soaps`

### Task 8: Real-data check

- [ ] **Step 1:** Run `python run.py stores --force` with a log file. Confirm incomplete stores are reported with reasons.
- [ ] **Step 2:** `python -m sotd.store_feeds match --month 2026-12 --proposals`. Expect about 27 of 47. Check every match by eye and explain any difference from the test.
- [ ] **Step 3:** Pair scents with the wrong brands; expect about 1 false match in 47
- [ ] **Step 4:** In parallel: full pytest, `ruff check`, `pyright`. Then search the branch diff for the configured private value and for private IP addresses; expect none.
- [ ] **Step 5:** Clean-clone check: clone the branch to a temporary directory with no `.env` or index, copy in only one `data/matched/` month, and run the `match --optional` and YAML convert commands that `propose-soaps` uses. Both succeed, and nothing is downloaded. Then confirm `run.py stores` starts there with no settings, using a one-line host file.
- [ ] **Step 6:** Report results. Ask before merging, setting the private value, or touching the NAS (the running supervisor needs a restart to load the new code).
