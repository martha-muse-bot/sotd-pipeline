"""Dependency wiring: every Python image and CI install from uv.lock, never pip."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PY_DOCKERFILES = ["Dockerfile.public-api", "Dockerfile.admin", "Dockerfile.pipeline"]


@pytest.mark.parametrize("name", PY_DOCKERFILES)
def test_dockerfile_installs_from_lock(name):
    text = (ROOT / "webui" / name).read_text()
    assert "COPY --from=ghcr.io/astral-sh/uv:0.12.1 /uv /bin/uv" in text
    assert "uv.lock" in text
    assert "uv sync --project /app --locked --no-dev" in text
    assert "ENV PATH=/opt/venv/bin:$PATH" in text
    assert "pip install" not in text
    assert "requirements" not in text
