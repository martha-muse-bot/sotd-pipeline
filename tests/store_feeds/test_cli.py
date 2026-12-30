"""Tests for ``python -m sotd.store_feeds``."""

import json
from datetime import datetime, timezone

import pytest

from sotd.store_feeds import cli
from sotd.store_feeds.client import FeedResult
from sotd.store_feeds.db import FeedIndex, Product
from sotd.store_feeds.run import latest_path


def soap(original, match_type=None, brand=None, scent=None, **extra):
    matched = {"brand": brand, "scent": scent} if match_type else None
    record = {
        "original": original,
        "normalized": original,
        "matched": matched,
        "match_type": match_type,
    }
    return {"id": "c1", "soap": record | extra}


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    rows = [
        soap("Stirling - Yue", "dash_split", "Stirling", "Yue"),
        soap("Stirling - Yue", "dash_split", "Stirling", "Yue"),
        soap("Stirling Nope", "brand", "Stirling Soap Co.", "Nope"),
        soap("Stirling - Unmatched One"),
        soap("ASDA Shave Gel"),
        soap("Snooting - Blind Date", overridden="Normalized"),
        soap("Stirling - Known", "exact", "Stirling Soap Co.", "Known"),
        {"id": "c2", "soap": None},
    ]
    (tmp_path / "matched").mkdir()
    (tmp_path / "matched" / "2026-12.json").write_text(json.dumps({"data": rows}))
    proposals = [
        {"type": "new_scent", "field": "soap", "brand": "Stirling Soap Co.", "model": "Yue"}
        | {"source_url": "https://www.newstore.com/products/yue"},
        {"type": "new_pattern", "field": "soap", "brand": "Stirling Soap Co.", "model": "Old"},
        {"type": "new_scent", "field": "soap", "brand": "B", "model": "S"}
        | {"source_url": "https://notafeed.com/x"},
    ]
    (tmp_path / "proposed").mkdir()
    (tmp_path / "proposed" / "2026-12.json").write_text(json.dumps({"proposals": proposals}))
    monkeypatch.setattr(cli, "link_status", lambda url: "ok")
    return tmp_path


@pytest.fixture
def index(data_dir):
    now = datetime.now(timezone.utc)
    titles = ["Yue Shave Soap 3oz", "Unmatched One Shave Soap"]
    products = [Product(t.lower(), t, "Stirling Soap Company", "", "", "") for t in titles]
    with FeedIndex(latest_path(data_dir)) as idx:
        idx.save_store("stirlingsoap.com", products, error=None, now=now)
        idx.finish_run(now)


def run_json(capsys, *args):
    code = cli.main([*args])
    return code, json.loads(capsys.readouterr().out)


def test_match_reports_found_missing_and_not_checked(data_dir, index, capsys):
    code, out = run_json(
        capsys, "match", "--month", "2026-12", "--json", "--data-dir", str(data_dir)
    )
    assert code == 0 and out["available"] is True
    assert [(m["brand"], m["scent"], m["link"]) for m in out["matches"]] == [
        ("Stirling", "Yue", "ok"),
        ("Stirling", "Unmatched One", "ok"),
    ]
    assert out["matches"][0]["is_shave_soap"] is True
    assert out["matches"][0]["is_exact_scent"] is True
    assert out["not_found"] == [{"brand": "Stirling Soap Co.", "scent": "Nope"}]
    assert out["not_checked"] == ["ASDA Shave Gel", "Snooting - Blind Date"]


def test_match_proposals(data_dir, index, capsys):
    args = ["match", "--month", "2026-12", "--proposals", "--json", "--data-dir", str(data_dir)]
    _, out = run_json(capsys, *args)
    assert [m["scent"] for m in out["matches"]] == ["Yue"]
    assert out["not_found"] == [{"brand": "B", "scent": "S"}]


def test_match_text_output(data_dir, index, capsys):
    assert cli.main(["match", "--month", "2026-12", "--data-dir", str(data_dir)]) == 0
    out = capsys.readouterr().out
    assert "https://stirlingsoap.com/products/yue shave soap 3oz" in out
    assert "2 of 3 soaps found" in out


def test_optional_without_index(data_dir, capsys):
    args = ["match", "--month", "2026-12", "--json", "--data-dir", str(data_dir)]
    assert cli.main([*args, "--optional"]) == 0
    out = capsys.readouterr()
    assert json.loads(out.out) == {"available": False, "matches": []}
    assert len(out.err.splitlines()) == 1 and "Store index not available" in out.err
    assert cli.main(args) == 1


def test_optional_with_damaged_index(data_dir, capsys):
    latest = latest_path(data_dir)
    latest.parent.mkdir()
    latest.write_bytes(b"not a database" * 100)
    args = ["match", "--month", "2026-12", "--json", "--optional", "--data-dir", str(data_dir)]
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out) == {"available": False, "matches": []}


def test_missing_month_file_is_a_clear_error(data_dir, index, capsys):
    assert cli.main(["match", "--month", "2020-01", "--data-dir", str(data_dir)]) == 1
    assert "matched/2020-01.json" in capsys.readouterr().err


def test_search_matches_all_words(data_dir, index, capsys):
    assert cli.main(["search", "stirling YUE", "--data-dir", str(data_dir)]) == 0
    out = capsys.readouterr().out
    assert "Yue Shave Soap 3oz" in out and "Unmatched One" not in out


def test_add_hosts_adds_only_real_feeds(data_dir, tmp_path, monkeypatch, capsys):
    hosts = tmp_path / "hosts.txt"
    hosts.write_text("known.com\n")
    monkeypatch.setattr(cli, "HOSTS_FILE", hosts)

    def probe(host, **_kwargs):
        if host == "newstore.com":
            return FeedResult([Product("a", "a", "", "", "", "")], "page limit 1 reached")
        return FeedResult([], "page 1: HTTP 404")

    monkeypatch.setattr(cli, "download", probe)
    assert cli.main(["add-hosts", "--month", "2026-12", "--data-dir", str(data_dir)]) == 0
    assert hosts.read_text() == "known.com\nnewstore.com\n"
    assert "newstore.com" in capsys.readouterr().out


@pytest.mark.parametrize(
    "url",
    ["https://127.0.0.1/x", "https://localhost/x", "https://{a,b}.com/x", "https://a_b/x", "junk"],
)
def test_add_hosts_never_contacts_invalid_hostnames(tmp_path, monkeypatch, url):
    (tmp_path / "proposed").mkdir()
    proposal = {"type": "new_scent", "field": "soap", "brand": "B", "model": "S", "source_url": url}
    path = tmp_path / "proposed" / "2026-12.json"
    path.write_text(json.dumps({"proposals": [proposal]}))
    hosts = tmp_path / "hosts.txt"
    hosts.write_text("known.com\n")
    monkeypatch.setattr(cli, "HOSTS_FILE", hosts)
    calls = []
    monkeypatch.setattr(cli, "download", lambda host, **_k: calls.append(host))
    assert cli.main(["add-hosts", "--month", "2026-12", "--data-dir", str(tmp_path)]) == 0
    assert calls == []
