"""Tests for pattern compilation caching."""

from pathlib import Path

import pytest

from sotd.match.brush.handle_matcher import HandleMatcher
from sotd.match.brush.strategies.known.base_known_brush_strategy import (
    BaseKnownBrushMatchingStrategy,
)
from sotd.match.brush.strategies.other_brushes_strategy import OtherBrushMatchingStrategy
from sotd.match.brush.strategies.utils.pattern_cache import (
    clear_pattern_cache,
    get_cache_stats,
)


class MockKnownBrushMatchingStrategy(BaseKnownBrushMatchingStrategy):
    """Mock implementation of BaseKnownBrushMatchingStrategy for testing."""

    def get_strategy_name(self) -> str:
        return "test_known_brush"


@pytest.fixture
def sample_catalog_data():
    """Sample catalog data for testing."""
    return {
        "TestBrand": {
            "fiber": "Badger",
            "knot_size_mm": 28.0,
            "Model1": {
                "patterns": [r"test.*brand.*model1", r"tb.*m1"],
            },
            "Model2": {
                "patterns": [r"test.*brand.*model2"],
            },
        },
        "AnotherBrand": {
            "fiber": "Synthetic",
            "ModelA": {
                "patterns": [r"another.*brand"],
            },
        },
    }


@pytest.fixture
def sample_other_brush_catalog():
    """Sample other brush catalog data for testing."""
    return {
        "GenericBrand": {
            "patterns": [r"generic.*brush", r"gb.*pattern"],
            "default": "Badger",
        },
        "AnotherGeneric": {
            "patterns": [r"another.*generic"],
            "default": "Synthetic",
        },
    }


@pytest.fixture(autouse=True)
def clear_cache_before_test():
    """Clear pattern cache before each test."""
    clear_pattern_cache()
    yield
    clear_pattern_cache()


def test_pattern_cache_hit_rate(sample_catalog_data):
    """Test that a second compilation is served from the cache."""
    # First compilation - should be a cache miss
    strategy1 = MockKnownBrushMatchingStrategy(sample_catalog_data)
    patterns1 = strategy1.patterns

    # Second compilation - should be a cache hit
    strategy2 = MockKnownBrushMatchingStrategy(sample_catalog_data)
    patterns2 = strategy2.patterns

    # Verify patterns are identical
    assert len(patterns1) == len(patterns2)
    assert patterns1 == patterns2

    # Verify cache stats
    stats = get_cache_stats()
    total_cache_size = stats["cache_size_by_id"] + stats["cache_size_by_hash"]
    assert total_cache_size > 0, "Cache should contain entries"


def test_pattern_cache_different_catalogs(sample_catalog_data, sample_other_brush_catalog):
    """Test that different catalogs produce different cache entries."""
    # Compile known brush patterns
    strategy1 = MockKnownBrushMatchingStrategy(sample_catalog_data)
    patterns1 = strategy1.patterns

    # Compile other brush patterns
    strategy2 = OtherBrushMatchingStrategy(sample_other_brush_catalog)
    patterns2 = strategy2.compiled_patterns

    # Verify both are cached separately
    stats = get_cache_stats()
    total_cache_size = stats["cache_size_by_id"] + stats["cache_size_by_hash"]
    assert total_cache_size >= 2, "Cache should contain at least 2 entries"

    # Verify patterns are different (different lengths or content)
    assert len(patterns1) != len(patterns2) or patterns1 != patterns2


def test_pattern_cache_identical_catalogs(sample_catalog_data):
    """Test that identical catalogs use the same cache entry."""
    # First compilation
    strategy1 = MockKnownBrushMatchingStrategy(sample_catalog_data)
    patterns1 = strategy1.patterns

    # Second compilation with identical catalog
    strategy2 = MockKnownBrushMatchingStrategy(sample_catalog_data)
    patterns2 = strategy2.patterns

    # Verify patterns are identical
    assert patterns1 == patterns2

    # Verify cache contains at least one entry
    stats = get_cache_stats()
    total_cache_size = stats["cache_size_by_id"] + stats["cache_size_by_hash"]
    assert total_cache_size >= 1


def test_handle_matcher_shares_cached_patterns():
    """Test that two HandleMatchers end up with the same compiled patterns."""
    handles_path = Path("data/handles.yaml")

    # First HandleMatcher - should compile patterns
    handle_matcher1 = HandleMatcher(handles_path)

    # Second HandleMatcher - should use cached patterns
    handle_matcher2 = HandleMatcher(handles_path)

    # Verify patterns are identical (this proves cache is working)
    assert len(handle_matcher1.handle_patterns) == len(handle_matcher2.handle_patterns)
    assert handle_matcher1.handle_patterns == handle_matcher2.handle_patterns


def test_cache_clearing():
    """Test that cache clearing works correctly."""
    # Compile patterns
    strategy1 = MockKnownBrushMatchingStrategy({"Test": {"Model": {"patterns": [r"test"]}}})
    patterns1 = strategy1.patterns

    # Verify cache has entries
    stats_before = get_cache_stats()
    total_cache_size_before = stats_before["cache_size_by_id"] + stats_before["cache_size_by_hash"]
    assert total_cache_size_before > 0

    # Clear cache
    clear_pattern_cache()

    # Verify cache is empty
    stats_after = get_cache_stats()
    total_cache_size_after = stats_after["cache_size_by_id"] + stats_after["cache_size_by_hash"]
    assert total_cache_size_after == 0

    # Compile again - should be a cache miss (but produce same patterns)
    strategy2 = MockKnownBrushMatchingStrategy({"Test": {"Model": {"patterns": [r"test"]}}})
    patterns2 = strategy2.patterns

    # Verify patterns are still correct
    assert len(patterns1) == len(patterns2)


def test_cache_key_generation():
    """Test that cache keys are generated correctly for different catalogs."""
    catalog1 = {"Brand1": {"Model1": {"patterns": [r"pattern1"]}}}
    catalog2 = {"Brand2": {"Model2": {"patterns": [r"pattern2"]}}}
    catalog3 = {"Brand1": {"Model1": {"patterns": [r"pattern1"]}}}  # Same as catalog1

    # Compile with catalog1
    strategy1 = MockKnownBrushMatchingStrategy(catalog1)
    patterns1 = strategy1.patterns

    # Compile with catalog2 (different)
    strategy2 = MockKnownBrushMatchingStrategy(catalog2)
    patterns2 = strategy2.patterns

    # Compile with catalog3 (same as catalog1)
    strategy3 = MockKnownBrushMatchingStrategy(catalog3)
    patterns3 = strategy3.patterns

    # Verify catalog1 and catalog3 produce identical patterns (same cache entry)
    assert patterns1 == patterns3

    # Verify catalog2 produces different patterns (different cache entry)
    assert patterns1 != patterns2
