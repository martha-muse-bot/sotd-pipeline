"""Broad speed ceilings for the pipeline's heavy paths.

These run everywhere, including shared CI runners under load, so they only catch serious
degradation (a lost cache, an accidental quadratic loop). Each limit is at least ten times
the time taken on the development Mac. Gradual drift shows up in the NAS phase-duration
metrics, not here. Do not tighten a limit to catch smaller changes.
"""

import json
import shutil
import time
from pathlib import Path
from typing import Any

import pytest

from sotd.aggregate.processor import aggregate_all
from sotd.match.run import process_month

REPO_DATA = Path(__file__).resolve().parents[2] / "data"
MONTH = "2025-01"
RECORDS = 300

MATCH_LIMIT_SECONDS = 30.0
AGGREGATE_LIMIT_SECONDS = 10.0

PRODUCTS = {
    "razor": ["Karve CB", "Gillette Super Speed", "Blackland Blackbird", "Merkur 34C"],
    "blade": ["Feather", "Astra Green", "Gillette Silver Blue", "Personna"],
    "brush": ["Simpson Chubby 2", "Omega 10049 boar", "Declaration B2", "Zenith 28mm boar"],
    "soap": [
        "Barrister and Mann - Seville",
        "Declaration Grooming - Original",
        "Stirling Soap Co - Barbershop",
        "House of Mammoth - Alive",
    ],
}


def _extracted_record(i: int) -> dict:
    record: dict[str, Any] = {"id": f"c{i}", "author": f"user{i % 50}"}
    for field, names in PRODUCTS.items():
        # The numbered suffix keeps every string new, so matching cannot be served from a cache
        text = f"{names[i % len(names)]} #{i}"
        record[field] = {"original": text, "normalized": text}
    return record


@pytest.fixture(scope="module")
def month_run(tmp_path_factory):
    """Match one synthetic month against the real catalogs; return (seconds, records)."""
    data = tmp_path_factory.mktemp("data")
    for catalog in REPO_DATA.glob("*.yaml"):
        shutil.copy(catalog, data)
    shutil.copytree(REPO_DATA / "correct_matches", data / "correct_matches")
    (data / "extracted").mkdir()
    extracted = {"meta": {"month": MONTH}, "data": [_extracted_record(i) for i in range(RECORDS)]}
    (data / "extracted" / f"{MONTH}.json").write_text(json.dumps(extracted))

    start = time.perf_counter()
    result = process_month(MONTH, data, force=True)
    seconds = time.perf_counter() - start

    assert result["status"] == "completed", result
    return seconds, json.loads((data / "matched" / f"{MONTH}.json").read_text())["data"]


def test_matching_a_month_is_not_drastically_slow(month_run):
    seconds, records = month_run

    assert len(records) == RECORDS
    for field in PRODUCTS:
        # Guards against a fast run that skipped the work
        assert sum(bool(r[field].get("matched")) for r in records) > RECORDS * 0.9, field
    assert seconds < MATCH_LIMIT_SECONDS


def test_aggregating_many_records_is_not_drastically_slow(month_run):
    records = month_run[1] * 20

    start = time.perf_counter()
    aggregated = aggregate_all(records, MONTH)
    seconds = time.perf_counter() - start

    for table in ("razors", "blades", "brushes", "soaps"):
        assert aggregated["data"][table], table
    assert seconds < AGGREGATE_LIMIT_SECONDS
