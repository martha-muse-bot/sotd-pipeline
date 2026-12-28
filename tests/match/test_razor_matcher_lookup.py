"""Tests for RazorMatcher case-insensitive correct-match lookup."""

import tempfile
from pathlib import Path

import yaml

from sotd.match.razor_matcher import RazorMatcher


class TestRazorMatcherLookup:
    """Test the case-insensitive lookup."""

    def setup_method(self):
        """Set up test fixtures with temporary correct_matches file."""
        # Create temporary directory for test files
        self.test_dir = tempfile.mkdtemp()

        # Create temporary correct_matches.yaml with test data
        self.correct_matches_path = Path(self.test_dir) / "correct_matches.yaml"
        test_correct_matches = {
            "razor": {
                "Gillette": {
                    "Super Speed": [
                        "gillette superspeed",
                        "gillette - superspeed",
                        "1951 gillette black tip superspeed",
                    ]
                },
                "Above the Tie": {"Atlas S1": ["att s1", "above the tie atlas s1"]},
            }
        }

        with open(self.correct_matches_path, "w") as f:
            yaml.dump(test_correct_matches, f)

    def test_case_insensitive_lookup(self):
        """Test that every case variation finds its correct match."""
        matcher = RazorMatcher(correct_matches_path=self.correct_matches_path)

        # Test with multiple case variations
        test_cases = [
            "Gillette Superspeed",
            "gillette superspeed",
            "GILLETTE SUPERSPEED",
            "Gillette - Superspeed",
            "att s1",
            "ATT S1",
            "Above The Tie Atlas S1",
            "1951 Gillette Black Tip SuperSpeed",
            "1951 gillette black tip superspeed",
        ]

        # Warm up the lookup dictionary
        matcher._build_case_insensitive_lookup()

        for test_case in test_cases:
            result = matcher._check_correct_matches(test_case)
            assert result is not None, f"Should find match for '{test_case}'"
            assert result["brand"] is not None

    def test_lookup_dictionary_building(self):
        """Test that the case-insensitive lookup dictionary is built correctly."""
        matcher = RazorMatcher(correct_matches_path=self.correct_matches_path)

        # Build the lookup dictionary
        lookup = matcher._build_case_insensitive_lookup()

        # Verify it's a dictionary
        assert isinstance(lookup, dict)

        # Verify it contains expected entries
        assert "gillette superspeed" in lookup
        assert "att s1" in lookup
        assert "above the tie atlas s1" in lookup

        # Verify the structure of entries
        superspeed_entry = lookup["gillette superspeed"]
        assert superspeed_entry["brand"] == "Gillette"
        assert superspeed_entry["model"] == "Super Speed"
        assert superspeed_entry["format"] == "DE"

    def test_lookup_dictionary_caching(self):
        """Test that the lookup dictionary is cached and not rebuilt unnecessarily."""
        matcher = RazorMatcher(correct_matches_path=self.correct_matches_path)

        # First call should build the dictionary
        lookup1 = matcher._build_case_insensitive_lookup()

        # Second call should use cached version (much faster)
        lookup2 = matcher._build_case_insensitive_lookup()

        # Should be the same object (cached)
        assert lookup1 is lookup2
