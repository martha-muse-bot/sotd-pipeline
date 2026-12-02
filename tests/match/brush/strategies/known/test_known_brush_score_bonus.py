# pylint: disable=redefined-outer-name
"""Tests for the catalog-defined per-pattern score_bonus on known_brush entries.

A known_brushes entry may declare ``score_bonus`` (default 0) to put a thumb on
the scale when a whole-brush pattern match competes with composite strategies
(automated_split earns +125 multiple_brands on collab strings).
"""

import pytest

from sotd.match.brush.config import BrushScoringConfig
from sotd.match.brush.scoring.engine import ScoringEngine
from sotd.match.brush.strategies.known.known_brush_strategy import KnownBrushMatchingStrategy


@pytest.fixture
def strategy():
    """Strategy with a bonus-carrying entry, a plain entry, and a knot-swap target."""
    catalog = {
        "Rad Dinosaur Creations x Chisel & Hound": {
            "Dino & Hound": {
                "score_bonus": 100,
                "patterns": ["dino ?\\& ?hound"],
                "knot": {
                    "brand": "Rad Dinosaur Creations",
                    "model": "Manchuridon",
                    "fiber": "Badger",
                    "knot_size_mm": 26,
                },
                "handle": {"brand": "Chisel & Hound"},
            }
        },
        "Barrister and Mann/Chisel & Hound": {
            "Broomstick": {
                "patterns": ["(chisel|hound).*broom"],
                "knot": {"brand": "Chisel & Hound", "fiber": "Badger", "knot_size_mm": 26},
                "handle": {"brand": "Chisel & Hound"},
            }
        },
    }
    return KnownBrushMatchingStrategy(catalog)


class TestScoreBonusFlow:
    """score_bonus flows from the catalog entry onto the MatchResult."""

    def test_bonus_carried_on_result(self, strategy):
        result = strategy.match("RDC/Chisel & Hound - Dino & Hound / Manchuridon Badger")
        assert result.matched is not None
        assert result.score_bonus == 100.0
        assert result.matched["brand"] == "Rad Dinosaur Creations x Chisel & Hound"
        assert result.matched["model"] == "Dino & Hound"

    def test_default_zero_without_bonus_field(self, strategy):
        result = strategy.match("Chisel & Hound Broomstick brush")
        assert result.matched is not None
        assert result.score_bonus == 0.0

    def test_no_match_still_zero(self, strategy):
        result = strategy.match("some unrelated brush")
        assert result.matched is None
        assert result.score_bonus == 0.0


class TestScoreBonusScoring:
    """ScoringEngine adds the bonus to the final score."""

    def _engine(self):
        return ScoringEngine(BrushScoringConfig())

    def test_bonus_added_to_base_score(self, strategy):
        engine = self._engine()
        result = strategy.match("RDC/Chisel & Hound - Dino & Hound / Manchuridon Badger")
        scored = engine.score_results([result], result.original)
        assert scored[0].score == pytest.approx(155.0 + 100.0)

    def test_bonus_beats_multi_brand_split_scenario(self, strategy):
        """155 + 100 must clear the composite ceiling (55 + 125 + 50 + 20 = 250)."""
        engine = self._engine()
        result = strategy.match("RDC/Chisel & Hound - Dino & Hound / Manchuridon Badger")
        scored = engine.score_results([result], result.original)
        assert scored[0].score is not None and scored[0].score > 250.0

    def test_plain_entry_unaffected(self, strategy):
        engine = self._engine()
        result = strategy.match("Chisel & Hound Broomstick brush")
        scored = engine.score_results([result], result.original)
        # known_brush base score only — no bonus, no complete-brush modifiers
        assert scored[0].score == pytest.approx(155.0)
