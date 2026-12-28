"""Tests for BrushEnricher pattern caching and fail-fast behavior."""

from unittest.mock import patch

import pytest

from sotd.enrich.brush_enricher import BrushEnricher


class TestBrushEnricherCaching:
    """Test caching in user intent detection."""

    @pytest.fixture
    def brush_enricher(self):
        """Create BrushEnricher instance for testing."""
        return BrushEnricher()

    @pytest.fixture
    def mock_handle_data(self):
        """Mock handle data for testing."""
        return {"brand": "Declaration", "model": "B2", "handle_maker": "Declaration"}

    @pytest.fixture
    def mock_knot_data(self):
        """Mock knot data for testing."""
        return {"brand": "Zenith", "model": "B2", "fiber": "Boar", "knot_size_mm": 26}

    def test_repeat_detection_is_consistent(self, brush_enricher, mock_handle_data, mock_knot_data):
        """Test that detection gives the same answer once patterns are compiled."""
        brush_string = "Declaration B2 in Zenith B2 Boar"

        # Mock pattern loading with multiple patterns to test compilation
        handle_patterns = ["declaration.*b2", "declaration", "b2.*declaration"]
        knot_patterns = ["zenith.*b2", "zenith", "b2.*zenith"]

        with (
            patch.object(brush_enricher, "_load_handle_patterns", return_value=handle_patterns),
            patch.object(brush_enricher, "_load_knot_patterns", return_value=knot_patterns),
        ):
            intent1 = brush_enricher._detect_user_intent(
                brush_string, mock_handle_data, mock_knot_data
            )

            intent2 = brush_enricher._detect_user_intent(
                brush_string, mock_handle_data, mock_knot_data
            )

            # Results should be identical
            assert intent1 == intent2
            assert intent1 in ["handle_primary", "knot_primary", "unknown"]

    def test_catalog_loader_cache(self, brush_enricher):
        """Test that a repeated load is served from the cache."""
        # Test handle patterns loading
        patterns1 = brush_enricher._load_handle_patterns("Alpha", "T-400")

        patterns2 = brush_enricher._load_handle_patterns("Alpha", "T-400")

        # Results should be identical
        assert patterns1 == patterns2

        # Test cache stats
        cache_stats = brush_enricher.catalog_loader.get_cache_stats()
        assert cache_stats["cache_hits"] > 0
        assert cache_stats["cache_misses"] > 0
        assert cache_stats["hit_rate_percent"] > 0

    def test_invalid_data_raises(self, brush_enricher):
        """Test that missing handle data fails fast."""
        # Test with invalid data that should trigger early exit
        invalid_handle_data = None
        invalid_knot_data = {"brand": "Zenith", "model": "B2"}

        # Should raise ValueError for invalid data (fail-fast behavior)
        with pytest.raises(ValueError):
            brush_enricher._detect_user_intent(
                "some string", invalid_handle_data, invalid_knot_data
            )

    def test_cache_clear(self, brush_enricher):
        """Test that clearing empties the cache and its counters."""
        # Load some patterns to populate cache
        brush_enricher._load_handle_patterns("Alpha", "T-400")
        brush_enricher._load_knot_patterns("Zenith", "B03 (aka B2)")

        # Verify cache has entries
        cache_stats_before = brush_enricher.catalog_loader.get_cache_stats()
        assert cache_stats_before["cached_patterns"] > 0

        # Clear cache
        brush_enricher.catalog_loader.clear_pattern_cache()

        # Verify cache is empty
        cache_stats_after = brush_enricher.catalog_loader.get_cache_stats()
        assert cache_stats_after["cached_patterns"] == 0
        assert cache_stats_after["cache_hits"] == 0
        assert cache_stats_after["cache_misses"] == 0
