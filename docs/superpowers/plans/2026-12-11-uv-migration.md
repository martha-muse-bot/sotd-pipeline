# uv Migration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace pip + `requirements*.txt` with uv + `pyproject.toml` + `uv.lock`, so the local venv, CI, and all three Python production images install the exact same locked versions.

**Architecture:** Dependencies move into `[project]` / `[dependency-groups]` in `pyproject.toml`; `uv.lock` pins the full transitive graph. The project is a non-packaged uv project (`package = false`): code still runs via `PYTHONPATH`, and nothing is pip-installed. Locally uv manages the existing `.venv` in place, so every `.venv/bin/python …` reference (agent docs, scripts) keeps working. Images install into `/opt/venv` via `uv sync --locked --no-dev`, with `/opt/venv/bin` first on `PATH`, so bare `python` (CMD, HEALTHCHECK, entrypoint) is unchanged.

**Tech Stack:** uv 0.12.1, Python 3.14, GitHub Actions (`astral-sh/setup-uv`), Docker (`ghcr.io/astral-sh/uv` copy-in).

**Spec:** No separate spec doc. The decision and rationale are in the 2026-12-11 session: no deps are pinned today (13 of 16 runtime deps unbounded), and 3 prod images + CI + local each resolve fresh, so CI-tested versions ≠ shipped versions.

## Global Constraints

- uv version pinned to **0.12.1** everywhere (CI action `version:`, Docker `COPY --from=ghcr.io/astral-sh/uv:0.12.1`).
- `requires-python = ">=3.14"`; images stay on `python:3.14-slim`; `UV_PYTHON_DOWNLOADS=never` in images (use the base image's interpreter).
- **Day-one version parity:** the initial `uv.lock` must pin every package to the version currently in `.venv` (`pip freeze` before migration). No upgrades in this change.
- Local env stays at `.venv/` (uv's default). Do not change `.venv/bin/python` references in agent docs, `scripts/publish-public-data.sh`, or `webui/scripts/manage-servers.sh`.
- `[tool.uv] package = false`. No build-system, no editable install; `PYTHONPATH=.` usage unchanged.
- Work on branch `chore/uv-migration` from `master`. The working tree has unrelated uncommitted edits to `data/correct_matches/razor.yaml` and `data/razors.yaml`: never stage them (`git add` explicit paths only, never `-A` / `.`).
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Before any push: `gh auth status --active` must show `nmrs`.

## Review Focus

1. **A dependency-only commit (just `pyproject.toml` + `uv.lock`) must rebuild and redeploy images.** Today `build.yml` triggers on `requirements.txt`; if the paths aren't updated, a lock bump ships nothing and the supervisor's git checkout runs new code against old deps. Test: Task 3 `test_ci_triggers_on_lock_changes`.
2. **`pyproject.toml` edited without re-locking** must fail loudly in CI and Docker, not silently re-resolve. Test: Task 2/3 assert `--locked` in every install command.
3. **Bare `python` in images must be the venv interpreter.** CMD, HEALTHCHECK and `deploy/pipeline/entrypoint.sh` all call `python`. Test: Task 2 asserts the `PATH` line; Task 2 Step 6 checks `sys.prefix == /opt/venv` in each built image.
4. **The public image must not ship dev tooling** (pytest, pyright, black). Test: Task 2 asserts `--no-dev`; Step 6 checks that `import pytest` fails in public-api.
5. **`make` run from a shell with no venv activated** (or one with an old `venv/` activated) must still use the locked env. Test: Task 3 Step 6 runs make targets with `VIRTUAL_ENV` unset.

---

### Task 1: pyproject dependencies + uv.lock at current versions

**Files:**
- Modify: `pyproject.toml` (add `[project]`, `[dependency-groups]`, `[tool.uv]` above `[tool.black]`)
- Create: `uv.lock` (generated)
- Scratch: `/private/tmp/claude-501/s/254886114668/scratchpad/freeze-before.txt`, `freeze-after.txt`

**Interfaces:**
- Produces: `pyproject.toml` `[project].dependencies` (runtime) and `[dependency-groups].dev`; `uv.lock`. Tasks 2–3 install with `uv sync --locked [--no-dev]`.

- [ ] **Step 1: Branch and snapshot current versions**

```bash
git switch -c chore/uv-migration
.venv/bin/python -m pip freeze > /private/tmp/claude-501/s/254886114668/scratchpad/freeze-before.txt
```
Expected: ~83 lines.

- [ ] **Step 2: Add project metadata to `pyproject.toml`**

```toml
[project]
name = "sotd-pipeline"
version = "0.0.0"
requires-python = ">=3.14"
dependencies = [
    "praw>=8.0.3,<9",
    "prawcore",            # imported directly (sotd/fetch/reddit.py)
    "prometheus_client>=0.20",
    "dateparser",
    "tqdm",
    "pyyaml",
    "pandas",
    "numpy",               # imported directly (aggregate, delta_calculator)
    "psutil",
    "tabulate",            # pandas.to_markdown backend
    "rich",
    "requests",            # imported directly (fetch_via_json)
    # WebUI API backend (shares the main env, see webui/api/README.md)
    "fastapi",
    "uvicorn[standard]",
    "pydantic",
    "python-multipart",
    "httpx",
    "rapidfuzz>=3.0.0",
    "prometheus-fastapi-instrumentator",
]

[dependency-groups]
dev = [
    "black",
    "ruff",
    "pytest",
    "pytest-asyncio",
    "pytest-cov",
    "pytest-xdist",
    "pyright",
    "yamllint",
]

[tool.uv]
package = false
```
These are the same specifiers as `requirements*.txt`, with three changes: `streamlit` is dropped (no `.py` file imports it), the duplicate `rich` is dropped from dev, and the three directly imported transitive packages (`prawcore`, `numpy`, `requests`) are now declared.

- [ ] **Step 3: Lock pinned to the freeze, then drop the pins**

Temporarily add to `[tool.uv]`: `constraint-dependencies = [...]` with one `"name==version"` string for every `==` line in `freeze-before.txt`. Generate the list with a one-liner; skip `-e` / `@` lines. Then:
```bash
uv lock
```
Remove the `constraint-dependencies` key and run `uv lock` again.
Expected: the second `uv lock` reports no `Updated` lines, because uv keeps versions that are already locked.

- [ ] **Step 4: Sync the existing `.venv` and verify parity**

```bash
uv sync
uv pip freeze > /private/tmp/claude-501/s/254886114668/scratchpad/freeze-after.txt
diff <(sort .../freeze-before.txt) <(sort .../freeze-after.txt) | grep '^>' || echo "no additions/changes"
```
Expected: `no additions/changes`. `<` lines (removals) should be only streamlit and its exclusive deps (altair, pyarrow, pydeck, tornado, watchdog, gitpython, …). Review the removal list and confirm that none of those are imported by repo code (Step 5 catches it if one is).

- [ ] **Step 5: Full quality gates against the uv-managed env**

```bash
PYTHONPATH=. uv run pytest tests/ -q -n auto
PYTHONPATH=. uv run pytest webui/api -q
uv run ruff check .
uv run black --check .
uv run pyright
```
Expected: same as the 2026-11-18 baseline. Python 4674 tests pass, webui/api passes, ruff and black are clean, pyright reports 0 errors and 0 warnings. Ruff now infers its target from `requires-python`; a new lint hit would be a real finding, so fix it rather than suppress it.

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml uv.lock
git commit -m "build: declare deps in pyproject and lock with uv (versions unchanged)"
```

---

### Task 2: Production Dockerfiles install from the lock

**Files:**
- Modify: `webui/Dockerfile.public-api:10-13`, `webui/Dockerfile.admin:12-15`, `webui/Dockerfile.pipeline:4-11`
- Create: `tests/deploy/test_uv_wiring.py` (+ `tests/deploy/__init__.py` if neighboring test dirs have one)
- Modify: `tests/pipeline_supervisor/test_dockerfile_content.py` (replace `test_requirements_has_prometheus_client`)

**Interfaces:**
- Consumes: `pyproject.toml`, `uv.lock` (Task 1).
- Produces: images whose `python` is `/opt/venv/bin/python`.

- [ ] **Step 1: Write the failing tests**

In `tests/deploy/test_uv_wiring.py`:
```python
PY_DOCKERFILES = ["Dockerfile.public-api", "Dockerfile.admin", "Dockerfile.pipeline"]

@pytest.mark.parametrize("name", PY_DOCKERFILES)
def test_dockerfile_installs_from_lock(name):
    text = (ROOT / "webui" / name).read_text()
    assert "COPY --from=ghcr.io/astral-sh/uv:0.12.1 /uv /bin/uv" in text
    assert "uv.lock" in text
    assert "uv sync --locked --no-dev" in text
    assert "ENV PATH=/opt/venv/bin:$PATH" in text
    assert "pip install" not in text
    assert "requirements" not in text
```
In `test_dockerfile_content.py`, replace the requirements test with `test_pyproject_has_prometheus_client`. It should parse `pyproject.toml` with `tomllib` and assert that some entry in `["project"]["dependencies"]` starts with `"prometheus_client"`.

- [ ] **Step 2: Run to verify failure**

Run: `PYTHONPATH=. uv run pytest tests/deploy tests/pipeline_supervisor/test_dockerfile_content.py -v`
Expected: the 3 parametrized cases FAIL (no uv line); `test_pyproject_has_prometheus_client` PASSES.

- [ ] **Step 3: Replace the pip block in each Dockerfile**

In each Python stage, replace `COPY requirements.txt …` + `RUN pip install …` with:
```dockerfile
COPY --from=ghcr.io/astral-sh/uv:0.12.1 /uv /bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH=/opt/venv/bin:$PATH
COPY pyproject.toml uv.lock /app/
RUN uv sync --project /app --locked --no-dev --no-cache
```
The test asserts `ENV PATH=/opt/venv/bin:$PATH` as a literal, so put `PATH` on its own `ENV` line, or adjust the assertion to match the multi-line form. Pick one and keep the test and the file consistent. In `Dockerfile.pipeline`, keep the `apt-get` layer first. Nothing else in the Dockerfiles changes (COPY lists, CMD, HEALTHCHECK, ENTRYPOINT).

- [ ] **Step 4: Run tests to verify they pass**

Run: `PYTHONPATH=. uv run pytest tests/deploy tests/pipeline_supervisor -v`
Expected: all PASS.

- [ ] **Step 5: Build all three images locally**

```bash
docker build -f webui/Dockerfile.public-api -t sotd-public-api:uv .
docker build -f webui/Dockerfile.admin      -t sotd-admin:uv .
docker build -f webui/Dockerfile.pipeline   -t sotd-pipeline:uv .
```
Expected: all three succeed. A `--locked` failure means `uv.lock` is stale, so go back to Task 1.

- [ ] **Step 6: Verify interpreter, deps, and dev exclusion in each image**

```bash
for img in sotd-public-api:uv sotd-admin:uv sotd-pipeline:uv; do
  docker run --rm --entrypoint python $img -c "import sys, fastapi, praw, pandas, numpy, uvicorn, prometheus_client; assert sys.prefix=='/opt/venv', sys.prefix; print('ok', sys.version)"
done
docker run --rm --entrypoint python sotd-public-api:uv -c "import pytest" && echo "FAIL: dev deps shipped" || echo "ok: no pytest"
docker run --rm --entrypoint sh sotd-public-api:uv -c "cd /app/webui && python -c 'import api.public_main'"
```
Expected: three `ok 3.14…` lines, then `ok: no pytest`, and the `public_main` import exits 0.

- [ ] **Step 7: Commit**

```bash
git add webui/Dockerfile.public-api webui/Dockerfile.admin webui/Dockerfile.pipeline tests/deploy tests/pipeline_supervisor/test_dockerfile_content.py
git commit -m "build(docker): install locked deps with uv in all python images"
```

---

### Task 3: CI, Makefile, and retire requirements files

**Files:**
- Modify: `.github/workflows/build.yml` (trigger `paths` at lines 5–11; the `test` job's python setup/install at lines 28–35; prefix `ruff`/`black`/`pytest` with `uv run`)
- Modify: `Makefile`
- Modify: `tests/deploy/test_uv_wiring.py` (add CI tests)
- Delete: `requirements.txt`, `requirements-dev.txt`

**Interfaces:**
- Consumes: `uv.lock` (Task 1); `tests/deploy/test_uv_wiring.py` (Task 2).
- Produces: `make install` = `uv sync --no-dev`, `make install-dev` = `uv sync`, `make lock` = `uv lock`, `make upgrade-deps` = `uv lock --upgrade && uv sync`.

- [ ] **Step 1: Write the failing tests**

```python
def test_ci_triggers_on_lock_changes():
    wf = (ROOT / ".github/workflows/build.yml").read_text()
    assert "- 'pyproject.toml'" in wf and "- 'uv.lock'" in wf
    assert "requirements" not in wf

def test_ci_installs_from_lock():
    wf = (ROOT / ".github/workflows/build.yml").read_text()
    assert "astral-sh/setup-uv@" in wf and 'version: "0.12.1"' in wf
    assert "uv sync --locked" in wf
    assert "pip install" not in wf
```

- [ ] **Step 2: Run to verify failure**

Run: `PYTHONPATH=. uv run pytest tests/deploy -v`
Expected: both new tests FAIL.

- [ ] **Step 3: Update `build.yml`**

- In the trigger `paths`, replace `'requirements.txt'` with `'pyproject.toml'` and `'uv.lock'`.
- Keep `actions/setup-python@v5` (3.14). After it, add `astral-sh/setup-uv@v6` with `version: "0.12.1"` and `enable-cache: true`.
- Replace the install step with `uv sync --locked`.
- Prefix the `ruff`, `black` and `pytest` invocations with `uv run`. Keep the deselect list untouched.

- [ ] **Step 4: Update the `Makefile`**

- Every recipe that calls bare `python`, `pytest`, `ruff`, `black` or `pyright` calls `uv run <tool>` instead. That covers `preprocess`, the `lint*` targets, `format`, `ruff-format`, `typecheck`, the `test-*` Python targets, and the pipeline phase targets.
- `install` → `uv sync --no-dev`; `install-dev` → `uv sync`.
- Add `lock` and `upgrade-deps` (exact commands in Interfaces), each with a `## ` help comment, and add both to `.PHONY`.

- [ ] **Step 5: Delete requirements files and check for stragglers**

```bash
git rm requirements.txt requirements-dev.txt
git grep -nE 'requirements(-dev)?\.txt|pip install' -- . ':!plans' ':!docs/superpowers' ':!data'
```
Expected: the remaining hits are only the docs that Task 4 rewrites or deletes: `README.md`, `deploy/README.md`, `docker/pipeline/*`, `.cursor/rules/*`, `linter_errors_todo.md`, `prompts/*`, `docs/*_spec.md`. Every one should be either in Task 4's list or a historical/prompt doc that you leave alone; list which in the commit body.

- [ ] **Step 6: Verify make works with no activated venv**

```bash
env -u VIRTUAL_ENV PATH="$(echo $PATH | tr ':' '\n' | grep -v venv | paste -sd:)" make lint typecheck test-fast
PYTHONPATH=. uv run pytest tests/deploy -v
```
Expected: all green; the tests in `tests/deploy` PASS.

- [ ] **Step 7: Commit**

```bash
git add .github/workflows/build.yml Makefile tests/deploy/test_uv_wiring.py
git commit -m "build(ci): uv sync --locked in CI, uv run in Makefile; drop requirements files"
```

---

### Task 4: Remove the legacy container, fix black target, update docs

**Files:**
- Delete: `docker/pipeline/` (the 2026-01 cron container, superseded by `webui/Dockerfile.pipeline` + the "sotd-pipeline stack" section in `deploy/README.md`; the deployed compose uses `ghcr.io/nmrs/sotd-pipeline-pipeline`) and `docs/pipeline_container_deployment.md` (documents only that legacy container)
- Modify: `pyproject.toml` (`[tool.black] target-version`)
- Modify: `CLAUDE.md`, `README.md` (setup lines ~80–90, environment lines ~285–287), `deploy/README.md:4`, `.cursor/rules/sotd-pipeline-core.mdc:29-31`
- Local only (untracked, gitignored): remove `venv/` (old Python 3.13 env)

- [ ] **Step 1: Confirm the legacy container is unreferenced, then delete it**

```bash
git grep -n "docker/pipeline\|pipeline_container_deployment" -- . ':!plans' ':!docker' ':!docs/pipeline_container_deployment.md'
```
Expected: no hits. Then `git rm -r docker/pipeline docs/pipeline_container_deployment.md`.

- [ ] **Step 2: Black target `py311` → `py314`**

Run `uv run black --check .` after the change. If black now wants to reformat any files, revert to `py311` and leave a TODO in the commit body. Formatting churn does not belong in this PR.

- [ ] **Step 3: Docs**

- `CLAUDE.md`: replace the "activate the venv first" note with: Makefile targets run through `uv run`, and `uv sync` installs or refreshes `.venv` from `uv.lock`. Add a Configuration bullet: "**Dependencies**: `pyproject.toml` + `uv.lock` (uv 0.12.1); `make lock` after editing deps, `make upgrade-deps` to upgrade; never `pip install` into `.venv` (the next `uv sync` removes it)."
- `README.md`: the setup steps become `uv sync` (with an install-uv link). Environment lines point to `pyproject.toml` / `uv.lock`.
- `deploy/README.md:4`: `requirements.txt` → `pyproject.toml`, `uv.lock`.
- `.cursor/rules/sotd-pipeline-core.mdc:29-31`: the package manager is uv; `uv sync` / `uv run`.

- [ ] **Step 4: Final full gate**

```bash
rm -rf venv
PYTHONPATH=. uv run pytest tests/ -q -n auto && PYTHONPATH=. uv run pytest webui/api -q
uv run ruff check . && uv run black --check . && uv run pyright
```
Expected: all green, with counts matching Task 1 Step 5 plus the new tests in `tests/deploy`.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml CLAUDE.md README.md deploy/README.md .cursor/rules/sotd-pipeline-core.mdc
git commit -m "chore: remove legacy cron container, document uv workflow"
```

---

### After the branch (main session, not a task)

- Open a PR (account `nmrs`). CI's `test` job must pass with `uv sync --locked`.
- After merge, the four images rebuild and Komodo redeploys the supervisor. Check that the next nightly supervisor run finishes healthy, and that sotd.jmoore.org `/api/product-usage/health` returns 200.
- Update the auto-memory `MEMORY.md` "Project Setup" lines (`uv sync`, `uv run pytest`) and the AgentMemory vault `projects/sotd-pipeline/status.md` (pull --rebase first, attribute).
- Optional follow-up, out of scope here: `dateparser` has no import sites and may be removable.
