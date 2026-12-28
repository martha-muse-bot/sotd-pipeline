#!/usr/bin/env python3
"""Tests for handle/knot dependency execution order."""

import pytest

from sotd.match.brush_matcher import BrushMatcher


class TestHandleKnotDependencyOrder:
    """Test the order handle/knot dependencies impose."""

    @pytest.fixture
    def scoring_matcher_with_dependencies(
        self,
        test_correct_matches_path,
        test_brushes_path,
        test_handles_path,
        test_knots_path,
        test_brush_scoring_config_path,
    ):
        """Create scoring matcher with dependencies configured."""
        return BrushMatcher(
            correct_matches_path=test_correct_matches_path,
            brushes_path=test_brushes_path,
            handles_path=test_handles_path,
            knots_path=test_knots_path,
            brush_scoring_config_path=test_brush_scoring_config_path,
        )

    def test_dependency_execution_order_optimization(self, scoring_matcher_with_dependencies):
        """Test that dependency execution order optimization works."""
        # Test with a case that should trigger dependencies
        test_case = "Wolf Whiskers RCE 1301 w/ Omega 10049 Boar"

        # Get strategy results
        strategy_results = (
            scoring_matcher_with_dependencies.strategy_orchestrator.run_all_strategies(test_case)
        )

        # Get strategy names
        strategy_names = [result.strategy for result in strategy_results if result.strategy]

        # Get optimized execution order
        optimized_order = (
            scoring_matcher_with_dependencies.strategy_dependency_manager.get_execution_order(
                strategy_names
            )
        )

        # Verify that BrushSplitter comes before HandleMatcher and KnotMatcher
        if "BrushSplitter" in optimized_order and "HandleMatcher" in optimized_order:
            brush_splitter_index = optimized_order.index("BrushSplitter")
            handle_matcher_index = optimized_order.index("HandleMatcher")
            assert (
                brush_splitter_index < handle_matcher_index
            ), "BrushSplitter should come before HandleMatcher"

        if "BrushSplitter" in optimized_order and "KnotMatcher" in optimized_order:
            brush_splitter_index = optimized_order.index("BrushSplitter")
            knot_matcher_index = optimized_order.index("KnotMatcher")
            assert (
                brush_splitter_index < knot_matcher_index
            ), "BrushSplitter should come before KnotMatcher"

        print("\nExecution Order Optimization:")
        print(f"Original order: {strategy_names}")
        print(f"Optimized order: {optimized_order}")
