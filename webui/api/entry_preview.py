"""Show what a proposed soap would add to the catalog and which posts it would match."""

import difflib
import json
import re
import shutil
import tempfile
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from sotd.match.soap_matcher import SoapMatcher
from sotd.match.types import MatchResult

from .catalog_updater import CatalogUpdater

MAX_ROWS = 20


def preview_entry(data_dir: Path, month: str, proposal: Dict[str, Any], link: str) -> Dict:
    """Apply the proposal to a copy of the catalog and compare the matches of the month's posts."""
    catalog = data_dir / "soaps.yaml"
    updater = CatalogUpdater(data_dir)
    brand, scent = proposal["brand"], proposal["model"]
    result: Dict[str, Any] = {
        "entry": "",
        "new_brand": brand not in updater._load_catalog("soap"),
        "in_catalog": proposal["type"] == "new_scent" and updater.has_soap_scent(brand, scent),
        "own_post": None,
        "posts": [],
        "confirmed_others": [],
        "confirmed_others_total": 0,
    }
    if result["in_catalog"]:
        return result

    correct_matches = data_dir / "correct_matches"
    before = _current_matcher(catalog, correct_matches, _versions(catalog, correct_matches))
    with tempfile.TemporaryDirectory() as folder:
        edited = Path(shutil.copy(catalog, folder))
        CatalogUpdater(edited.parent).apply_soap(proposal, link)
        after = SoapMatcher(edited, correct_matches)
        result["entry"] = _added_lines(catalog, edited)

    patterns = [re.compile(p, re.IGNORECASE) for p in proposal["patterns"]]
    name = _name(brand, scent)

    def fits(text: str) -> bool:
        return any(p.search(text) for p in patterns)

    others = [
        {"text": text, "soap": _name(b, s)}
        for b, scents in before.correct_matches.items()
        for s, texts in (scents or {}).items()
        if _name(b, s) != name
        for text in texts or []
        if fits(str(text))
    ]
    result["confirmed_others"] = others[:MAX_ROWS]
    result["confirmed_others_total"] = len(others)

    posts = _soap_texts(data_dir / "matched" / f"{month}.json")
    own = posts.get(proposal.get("comment_id") or "")
    if own:
        result["own_post"] = {"text": own, "matches": fits(own) and _soap(after.match(own)) == name}
    for text, count in Counter(posts.values()).most_common():
        old, new = before.match(text), after.match(text)
        if not fits(text) and _soap(old) == _soap(new):
            continue
        result["posts"].append(
            {
                "text": text,
                "count": count,
                "before": _soap(old),
                "after": _soap(new),
                "result": "matches" if _soap(new) == name else "kept" if fits(text) else "changed",
            }
        )
    return result


@lru_cache(maxsize=1)
def _current_matcher(catalog: Path, correct_matches: Path, versions: tuple) -> SoapMatcher:
    """The matcher for the catalog as it is; ``versions`` makes a changed file count as new."""
    return SoapMatcher(catalog, correct_matches)


def _versions(catalog: Path, correct_matches: Path) -> tuple:
    files = [catalog, *sorted(correct_matches.rglob("*.yaml"))]
    return tuple((str(f), f.stat().st_mtime_ns, f.stat().st_size) for f in files)


def _soap_texts(path: Path) -> Dict[str, str]:
    """The month's soaps by comment, as the matcher reads them."""
    if not path.exists():
        return {}
    soaps = {
        r.get("id"): r["soap"]
        for r in json.loads(path.read_text(encoding="utf-8")).get("data") or []
        if r.get("soap")
    }
    return {i: s.get("normalized") or s.get("original") or "" for i, s in soaps.items()}


def _added_lines(old: Path, new: Path) -> str:
    diff = difflib.ndiff(
        old.read_text(encoding="utf-8").splitlines(), new.read_text(encoding="utf-8").splitlines()
    )
    return "\n".join(line[2:] for line in diff if line.startswith("+ "))


def _name(brand: Any, scent: Any) -> str:
    return f"{brand} - {scent}"


def _soap(match: Optional[MatchResult]) -> str:
    if match is None or not match.matched:
        return ""
    return _name(match.matched.get("brand"), match.matched.get("scent"))


def clean_patterns(patterns: List[Any]) -> List[str]:
    """The patterns without blanks and repeats.

    Raises:
        ValueError: if there is none, or one is invalid or fits any text.
    """
    cleaned = list(dict.fromkeys(str(p).strip() for p in patterns if str(p or "").strip()))
    if not cleaned:
        raise ValueError("Enter at least one pattern")
    for pattern in cleaned:
        try:
            compiled = re.compile(pattern, re.IGNORECASE)
        except re.error as e:
            raise ValueError(f"'{pattern}' is not a valid pattern: {e}") from e
        if compiled.search(""):
            raise ValueError(f"'{pattern}' fits any text")
    return cleaned
