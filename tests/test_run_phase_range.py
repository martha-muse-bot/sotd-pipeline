"""Tests for community-phase wiring in the root run.py dispatch."""

import pytest

from run import get_phase_range


def test_community_single_phase():
    assert get_phase_range("community") == ["community"]


def test_default_pipeline_excludes_community():
    assert get_phase_range("") == ["fetch", "extract", "match", "enrich", "aggregate", "report"]


def test_fetch_json_still_excluded_from_default():
    assert "fetch_json" not in get_phase_range("")


def test_ranges_involving_community_are_rejected():
    with pytest.raises(ValueError):
        get_phase_range("fetch:community")
    with pytest.raises(ValueError):
        get_phase_range("community:report")


def test_fetch_json_open_range_excludes_community():
    assert get_phase_range("fetch_json:") == [
        "fetch_json",
        "extract",
        "match",
        "enrich",
        "aggregate",
        "report",
    ]


def test_fetch_json_to_community_range_is_rejected():
    with pytest.raises(ValueError):
        get_phase_range("fetch_json:community")


def test_stores_is_single_phase_only():
    assert get_phase_range("stores") == ["stores"]
    assert "stores" not in get_phase_range("")
    assert "stores" not in get_phase_range("fetch_json:")
    for bad in ("fetch:stores", "stores:report", "fetch_json:stores"):
        with pytest.raises(ValueError):
            get_phase_range(bad)
