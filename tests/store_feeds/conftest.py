"""Shared fixtures for the store feed tests."""

import pytest

from sotd.store_feeds.freshness import REMOTE_SETTING


@pytest.fixture(autouse=True)
def no_real_snapshot_source(monkeypatch):
    """Keep tests from reading the developer's own .env and contacting their server."""
    monkeypatch.setenv(REMOTE_SETTING, "")
