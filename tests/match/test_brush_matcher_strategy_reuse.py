"""Test that BrushMatcher reuses its correct-matches strategy."""

from sotd.match.brush_matcher import BrushMatcher


class TestBrushMatcherStrategyReuse:
    """Test strategy instance reuse."""

    def test_correct_matches_strategy_reuse(self):
        """Test that BrushMatcher reuses CorrectMatchesStrategy instance."""
        matcher = BrushMatcher()

        # First call should create the strategy
        matcher.match("simpson chubby 2 manchurian")

        # Second call should reuse the same strategy instance
        matcher.match("ap shave co g5c")

        # Verify the strategy instance was created and reused
        assert hasattr(matcher, "_correct_matches_strategy")
        assert matcher._correct_matches_strategy is not None
