#!/usr/bin/env python3
"""Competition tag utilities for the SOTD pipeline."""

import re
from pathlib import Path
from typing import Dict, List

import yaml

# Parsed files, keyed by the path they were read from
_COMPETITION_TAGS_CACHE: Dict[Path, Dict[str, List[str]]] = {}

# The tags are code configuration tracked in the repo, so the default is the checkout's copy,
# not SOTD_DATA_DIR (the NAS does not sync this file into its data volume).
_DEFAULT_TAGS_PATH = Path(__file__).resolve().parents[2] / "data" / "competition_tags.yaml"


def clear_competition_tags_cache() -> None:
    """Clear the competition tags cache to force reload from file."""
    _COMPETITION_TAGS_CACHE.clear()


def load_competition_tags(tags_path: Path | None = None) -> Dict[str, List[str]]:
    """
    Load competition tags configuration from YAML file.

    Args:
        tags_path: Path to competition tags file. Defaults to the repo's
            data/competition_tags.yaml, whatever the working directory.

    Returns:
        Dictionary with 'strip_tags' and 'preserve_tags' lists.
    """
    if tags_path is None:
        tags_path = _DEFAULT_TAGS_PATH

    if tags_path not in _COMPETITION_TAGS_CACHE:
        _COMPETITION_TAGS_CACHE[tags_path] = _read_competition_tags(tags_path)
    return _COMPETITION_TAGS_CACHE[tags_path]


def _read_competition_tags(tags_path: Path) -> Dict[str, List[str]]:
    """Read one tags file; a missing or corrupted file means no tags."""
    if not tags_path.exists():
        return {"strip_tags": [], "preserve_tags": []}

    try:
        with tags_path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        return {
            "strip_tags": data.get("strip_tags", []),
            "preserve_tags": data.get("preserve_tags", []),
        }
    except Exception:
        return {"strip_tags": [], "preserve_tags": []}


def strip_competition_tags(value: str, competition_tags: Dict[str, List[str]] | None = None) -> str:
    """
    Strip competition tags from a string while preserving useful ones.

    Args:
        value: Input string that may contain competition tags
        competition_tags: Configuration of tags to strip/preserve. If None, loads from file.

    Returns:
        String with unwanted competition tags removed
    """
    if not isinstance(value, str):
        return value

    # Load competition tags if not provided
    if competition_tags is None:
        competition_tags = load_competition_tags()

    # Get tags to strip and preserve
    strip_tags = competition_tags.get("strip_tags", [])
    preserve_tags = competition_tags.get("preserve_tags", [])

    if not strip_tags:
        return value

    # Create a list of tags to actually strip (exclude preserve_tags)
    tags_to_strip = [tag for tag in strip_tags if tag not in preserve_tags]

    if not tags_to_strip:
        return value

    # Build regex pattern to match tags with word boundaries
    # This ensures we match whole tags, not partial matches
    # Also handle tags that might be wrapped in backticks or asterisks
    # Match both $ and # prefixes for competition tags
    strip_pattern = r"[`*]*[\$#](" + "|".join(re.escape(tag) for tag in tags_to_strip) + r")\b[`*]*"

    # Remove the tags and clean up extra whitespace
    cleaned = re.sub(strip_pattern, "", value, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned)  # Normalize whitespace
    cleaned = cleaned.strip()

    return cleaned
