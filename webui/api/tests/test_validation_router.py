"""Tests for the validation router — agent output review endpoints."""

import json
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def tmp_data_dir(tmp_path):
    """Create a temporary data directory with verified/proposed subdirectories."""
    # verified/
    verified_dir = tmp_path / "verified"
    verified_dir.mkdir()
    verified_data = [
        {
            "field": "soap",
            "original": "mammoth tobacconist",
            "matched": {"brand": "House of Mammoth", "scent": "Tobacconist"},
            "verdict": "correct",
            "confidence": 0.95,
        },
        {
            "field": "razor",
            "original": "karve cb",
            "matched": {"brand": "Karve", "model": "Christopher Bradley"},
            "verdict": "incorrect",
            "confidence": 0.3,
        },
    ]
    (verified_dir / "2026-02.json").write_text(json.dumps(verified_data, indent=2))

    # proposed/
    proposed_dir = tmp_path / "proposed"
    proposed_dir.mkdir()
    # Real proposed files are {"metadata": ..., "proposals": [...]} — see
    # data/proposed/*.json. The legacy bare-list format broke the router,
    # which reads proposed_data.get("proposals", []).
    proposed_data = {
        "metadata": {"month": "2026-02", "generated_by": "test"},
        "proposals": [
            {
                "type": "new_scent",
                "field": "soap",
                "brand": "House of Mammoth",
                "model": "Cerulean",
                "suggested_pattern": "mammoth.*cerulean",
                "confidence": 0.9,
            },
            {
                "type": "new_pattern",
                "field": "razor",
                "brand": "Karve",
                "model": "Christopher Bradley",
                "suggested_pattern": "karve.*cb.*sb",
                "confidence": 0.85,
            },
        ],
    }
    (proposed_dir / "2026-02.json").write_text(json.dumps(proposed_data, indent=2))

    # validation/ for rejections
    validation_dir = tmp_path / "validation"
    validation_dir.mkdir()

    # correct_matches/ for bulk-approve
    correct_matches_dir = tmp_path / "correct_matches"
    correct_matches_dir.mkdir()

    # Catalog files for CatalogUpdater
    import yaml

    soaps = {
        "House of Mammoth": {
            "patterns": ["(?:house of )?mammoth"],
            "scents": {
                "Tobacconist": {"patterns": ["mammoth.*tobacconist"]},
            },
        }
    }
    (tmp_path / "soaps.yaml").write_text(yaml.dump(soaps, default_flow_style=False))

    razors = {"Karve": {"Christopher Bradley": {"patterns": ["karve.*(?:christopher|cb)"]}}}
    (tmp_path / "razors.yaml").write_text(yaml.dump(razors, default_flow_style=False))

    blades = {
        "DE": {"Astra": {"Superior Platinum": {"patterns": ["astra.*(?:superior|sp|green)"]}}}
    }
    (tmp_path / "blades.yaml").write_text(yaml.dump(blades, default_flow_style=False))

    brushes = {
        "known_brushes": {
            "Chisel & Hound": {
                "V21 Fanchurian": {
                    "fiber": "Badger",
                    "knot_size_mm": 28,
                    "patterns": ["chisel.*hound.*v21.*fanchurian"],
                }
            }
        }
    }
    (tmp_path / "brushes.yaml").write_text(yaml.dump(brushes, default_flow_style=False))

    return tmp_path


@pytest.fixture
def client(tmp_data_dir):
    """Create a TestClient wired to the tmp data directory."""
    import webui.api.validation as validation_mod

    validation_mod.configure(tmp_data_dir)

    from fastapi import FastAPI

    from webui.api.validation import router

    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


# ---------------------------------------------------------------------------
# GET /api/validation/verified/{month}
# ---------------------------------------------------------------------------
class TestGetVerified:
    def test_returns_data_for_existing_month(self, client):
        resp = client.get("/api/validation/verified/2026-02")
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, list)
        assert len(data) == 2
        assert data[0]["field"] == "soap"
        assert data[0]["verdict"] == "correct"

    def test_returns_404_for_missing_month(self, client):
        resp = client.get("/api/validation/verified/2099-01")
        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"].lower()


# ---------------------------------------------------------------------------
# GET /api/validation/proposed/{month}
# ---------------------------------------------------------------------------
class TestGetProposed:
    def test_returns_data_for_existing_month(self, client):
        resp = client.get("/api/validation/proposed/2026-02")
        assert resp.status_code == 200
        data = resp.json()
        # Proposed files are {"metadata": ..., "proposals": [...]}
        assert isinstance(data, dict)
        assert len(data["proposals"]) == 2
        assert data["proposals"][0]["type"] == "new_scent"
        assert data["proposals"][0]["brand"] == "House of Mammoth"

    def test_returns_404_for_missing_month(self, client):
        resp = client.get("/api/validation/proposed/2099-01")
        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"].lower()


# ---------------------------------------------------------------------------
# GET /api/validation/months
# ---------------------------------------------------------------------------
class TestGetMonths:
    def test_returns_list_of_validated_months(self, client):
        resp = client.get("/api/validation/months")
        assert resp.status_code == 200
        data = resp.json()
        assert "months" in data
        assert "2026-02" in data["months"]

    def test_includes_months_from_both_directories(self, client, tmp_data_dir):
        """A month that only exists in verified/ should still appear."""
        (tmp_data_dir / "verified" / "2025-12.json").write_text("[]")
        resp = client.get("/api/validation/months")
        months = resp.json()["months"]
        assert "2025-12" in months
        assert "2026-02" in months

    def test_deduplicates_months(self, client):
        """2026-02 exists in both verified/ and proposed/ but should appear once."""
        resp = client.get("/api/validation/months")
        months = resp.json()["months"]
        assert months.count("2026-02") == 1

    def test_months_sorted_descending(self, client, tmp_data_dir):
        """Most recent month first."""
        (tmp_data_dir / "proposed" / "2025-06.json").write_text("[]")
        resp = client.get("/api/validation/months")
        months = resp.json()["months"]
        assert months == sorted(months, reverse=True)


# ---------------------------------------------------------------------------
# POST /api/validation/accept-proposal
# ---------------------------------------------------------------------------
class TestAcceptProposal:
    def test_applies_proposal_to_catalog(self, client, tmp_data_dir):
        """Accepting a proposal should write to the catalog via CatalogUpdater."""
        import yaml

        resp = client.post(
            "/api/validation/accept-proposal",
            json={"month": "2026-02", "proposal_index": 0},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True

        # Verify catalog was updated
        catalog = yaml.safe_load((tmp_data_dir / "soaps.yaml").read_text())
        assert "Cerulean" in catalog["House of Mammoth"]["scents"]

    def test_marks_proposal_as_accepted_in_file(self, client, tmp_data_dir):
        resp = client.post(
            "/api/validation/accept-proposal",
            json={"month": "2026-02", "proposal_index": 0},
        )
        assert resp.status_code == 200

        proposed = json.loads((tmp_data_dir / "proposed" / "2026-02.json").read_text())
        assert proposed["proposals"][0]["_status"] == "accepted"
        assert "_accepted_at" in proposed["proposals"][0]

    def test_returns_404_for_missing_month(self, client):
        resp = client.post(
            "/api/validation/accept-proposal",
            json={"month": "2099-01", "proposal_index": 0},
        )
        assert resp.status_code == 404

    def test_returns_400_for_invalid_index(self, client):
        resp = client.post(
            "/api/validation/accept-proposal",
            json={"month": "2026-02", "proposal_index": 99},
        )
        assert resp.status_code == 400

    def test_uses_edited_proposal_when_provided(self, client, tmp_data_dir):
        """If the user edited the proposal before accepting, use the edited version."""
        import yaml

        edited = {
            "type": "new_scent",
            "field": "soap",
            "brand": "House of Mammoth",
            "model": "Cerulean (Edited)",
            "suggested_pattern": "mammoth.*cerulean.*edited",
            "confidence": 0.95,
        }
        resp = client.post(
            "/api/validation/accept-proposal",
            json={"month": "2026-02", "proposal_index": 0, "edited_proposal": edited},
        )
        assert resp.status_code == 200

        catalog = yaml.safe_load((tmp_data_dir / "soaps.yaml").read_text())
        assert "Cerulean (Edited)" in catalog["House of Mammoth"]["scents"]

    def test_rejects_already_accepted_proposal(self, client):
        """Cannot accept a proposal that is already accepted."""
        # Accept first
        client.post(
            "/api/validation/accept-proposal",
            json={"month": "2026-02", "proposal_index": 0},
        )
        # Try again
        resp = client.post(
            "/api/validation/accept-proposal",
            json={"month": "2026-02", "proposal_index": 0},
        )
        assert resp.status_code == 409


# ---------------------------------------------------------------------------
# POST /api/validation/reject-proposal
# ---------------------------------------------------------------------------
class TestRejectProposal:
    def test_appends_to_rejections_file(self, client, tmp_data_dir):
        resp = client.post(
            "/api/validation/reject-proposal",
            json={
                "month": "2026-02",
                "proposal_index": 0,
                "reason": "Not a real product",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True

        rejections_path = tmp_data_dir / "validation" / "rejections.json"
        rejections = json.loads(rejections_path.read_text())
        assert len(rejections) == 1
        assert rejections[0]["reason"] == "Not a real product"
        assert rejections[0]["month"] == "2026-02"

    def test_marks_proposal_as_rejected_in_file(self, client, tmp_data_dir):
        client.post(
            "/api/validation/reject-proposal",
            json={"month": "2026-02", "proposal_index": 1},
        )
        proposed = json.loads((tmp_data_dir / "proposed" / "2026-02.json").read_text())
        assert proposed["proposals"][1]["_status"] == "rejected"
        assert "_rejected_at" in proposed["proposals"][1]

    def test_returns_404_for_missing_month(self, client):
        resp = client.post(
            "/api/validation/reject-proposal",
            json={"month": "2099-01", "proposal_index": 0},
        )
        assert resp.status_code == 404

    def test_returns_400_for_invalid_index(self, client):
        resp = client.post(
            "/api/validation/reject-proposal",
            json={"month": "2026-02", "proposal_index": 99},
        )
        assert resp.status_code == 400

    def test_reason_is_optional(self, client, tmp_data_dir):
        resp = client.post(
            "/api/validation/reject-proposal",
            json={"month": "2026-02", "proposal_index": 0},
        )
        assert resp.status_code == 200

        rejections_path = tmp_data_dir / "validation" / "rejections.json"
        rejections = json.loads(rejections_path.read_text())
        assert rejections[0].get("reason") is None

    def test_rejects_already_rejected_proposal(self, client):
        """Cannot reject a proposal that is already rejected."""
        client.post(
            "/api/validation/reject-proposal",
            json={"month": "2026-02", "proposal_index": 0},
        )
        resp = client.post(
            "/api/validation/reject-proposal",
            json={"month": "2026-02", "proposal_index": 0},
        )
        assert resp.status_code == 409

    def test_appends_to_existing_rejections_file(self, client, tmp_data_dir):
        """Multiple rejections append to the same file."""
        client.post(
            "/api/validation/reject-proposal",
            json={"month": "2026-02", "proposal_index": 0, "reason": "first"},
        )
        client.post(
            "/api/validation/reject-proposal",
            json={"month": "2026-02", "proposal_index": 1, "reason": "second"},
        )
        rejections_path = tmp_data_dir / "validation" / "rejections.json"
        rejections = json.loads(rejections_path.read_text())
        assert len(rejections) == 2


# ---------------------------------------------------------------------------
# POST /api/validation/bulk-approve
# ---------------------------------------------------------------------------
class TestBulkApprove:
    def test_delegates_to_queue_manager(self, client, tmp_data_dir):
        """bulk-approve should call QueueManager.add_operation for correct_matches."""
        with patch("webui.api.validation.QueueManager") as MockQM:
            mock_instance = MagicMock()
            mock_instance.add_operation.return_value = "op_12345"
            MockQM.return_value = mock_instance

            matches = [
                {"original": "mammoth tobacconist", "matched": {"brand": "House of Mammoth"}},
            ]
            resp = client.post(
                "/api/validation/bulk-approve",
                json={"field": "soap", "matches": matches},
            )
            assert resp.status_code == 200
            result = resp.json()
            assert result["success"] is True
            assert result["operation_id"] == "op_12345"

            mock_instance.add_operation.assert_called_once_with("mark_correct", "soap", matches)

    def test_returns_400_for_empty_matches(self, client):
        resp = client.post(
            "/api/validation/bulk-approve",
            json={"field": "soap", "matches": []},
        )
        assert resp.status_code == 400

    def test_returns_400_for_invalid_field(self, client):
        resp = client.post(
            "/api/validation/bulk-approve",
            json={
                "field": "invalid_field",
                "matches": [{"original": "x", "matched": {}}],
            },
        )
        assert resp.status_code == 400


# ---------------------------------------------------------------------------
# Reviewing proposed soaps: link checks, replaced links, soaps already added
# ---------------------------------------------------------------------------
class TestProposalLinks:
    PAGE = (
        "<title>Cerulean Soap</title><meta property='og:image' content='https://x.example/a.jpg'>"
    )

    @pytest.fixture
    def opened(self, monkeypatch):
        """Serve every link from memory and record which ones were opened."""
        import webui.api.validation as validation_mod
        from sotd.match.tools import proposal_links
        from sotd.store_feeds.client import Response

        validation_mod._link_checks.clear()
        urls = []

        def get(url):
            urls.append(url)
            return Response(404 if "dead" in url else 200, self.PAGE)

        monkeypatch.setattr(proposal_links, "_open", get)
        return urls

    @staticmethod
    def set_proposal(data_dir, **values):
        path = data_dir / "proposed" / "2026-02.json"
        data = json.loads(path.read_text())
        data["proposals"][0].update(values)
        path.write_text(json.dumps(data))

    def checks(self, client, query=""):
        resp = client.get(f"/api/validation/link-checks/2026-02?field=soap{query}")
        assert resp.status_code == 200
        return resp.json()["checks"]

    def test_checks_pending_proposals_by_index(self, client, tmp_data_dir, opened):
        self.set_proposal(tmp_data_dir, source_url="https://x.example/cerulean")
        checks = self.checks(client)
        assert list(checks) == ["0"]
        assert checks["0"]["status"] == "found"
        assert checks["0"]["image_url"] == "https://x.example/a.jpg"

    def test_opens_a_link_again_only_when_asked(self, client, tmp_data_dir, opened):
        self.set_proposal(tmp_data_dir, source_url="https://x.example/cerulean")
        self.checks(client)
        self.checks(client)
        assert len(opened) == 1
        self.checks(client, "&refresh=true")
        assert len(opened) == 2

    def test_skips_reviewed_proposals(self, client, tmp_data_dir, opened):
        self.set_proposal(tmp_data_dir, source_url="https://x.example/a", _status="rejected")
        assert self.checks(client) == {} and opened == []

    def test_missing_month(self, client):
        assert client.get("/api/validation/link-checks/2020-01?field=soap").status_code == 404

    def test_replacing_a_link_saves_it(self, client, tmp_data_dir, opened):
        self.set_proposal(tmp_data_dir, source_url="https://x.example/dead")
        assert self.checks(client)["0"]["status"] == "gone"
        body = {"month": "2026-02", "proposal_index": 0, "source_url": " https://x.example/new "}
        assert client.post("/api/validation/update-link", json=body).status_code == 200
        saved = json.loads((tmp_data_dir / "proposed" / "2026-02.json").read_text())
        assert saved["proposals"][0]["source_url"] == "https://x.example/new"
        assert self.checks(client)["0"]["status"] == "found"

    @pytest.mark.parametrize("url", ["", "javascript:alert(1)", "store.example/a"])
    def test_replacement_must_be_a_web_address(self, client, url):
        body = {"month": "2026-02", "proposal_index": 0, "source_url": url}
        assert client.post("/api/validation/update-link", json=body).status_code == 400

    def test_soap_already_in_the_catalog_is_marked(self, client, tmp_data_dir):
        proposals = client.get("/api/validation/proposed/2026-02").json()["proposals"]
        assert [p.get("_in_catalog") for p in proposals] == [False, None]
        self.set_proposal(tmp_data_dir, model="tobacconist")
        proposals = client.get("/api/validation/proposed/2026-02").json()["proposals"]
        assert proposals[0]["_in_catalog"] is True

    def test_accepting_a_soap_already_in_the_catalog_leaves_the_catalog_alone(
        self, client, tmp_data_dir
    ):
        self.set_proposal(tmp_data_dir, model="Tobacconist")
        before = (tmp_data_dir / "soaps.yaml").read_text()
        body = {"month": "2026-02", "proposal_index": 0}
        resp = client.post("/api/validation/accept-proposal", json=body)
        assert resp.status_code == 200 and "already" in resp.json()["message"]
        assert (tmp_data_dir / "soaps.yaml").read_text() == before
        saved = json.loads((tmp_data_dir / "proposed" / "2026-02.json").read_text())
        assert saved["proposals"][0]["_status"] == "accepted"

    def accept(self, client):
        body = {"month": "2026-02", "proposal_index": 0}
        assert client.post("/api/validation/accept-proposal", json=body).status_code == 200

    def test_accepting_keeps_the_link_next_to_the_scent(self, client, tmp_data_dir, opened):
        self.set_proposal(tmp_data_dir, source_url="https://x.example/cerulean")
        self.accept(client)
        assert (
            "    Cerulean: # https://x.example/cerulean\n"
            in (tmp_data_dir / "soaps.yaml").read_text()
        )

    @pytest.mark.parametrize(
        "url", ["https://x.example/dead", "https://wetshavingdatabase.com/software/cerulean/"]
    )
    def test_accepting_does_not_keep_a_link_that_proves_nothing(
        self, client, tmp_data_dir, opened, url
    ):
        self.set_proposal(tmp_data_dir, source_url=url)
        self.accept(client)
        text = (tmp_data_dir / "soaps.yaml").read_text()
        assert "    Cerulean:\n" in text and url not in text


class TestEditedEntry:
    @pytest.fixture(autouse=True)
    def month(self, client, tmp_data_dir, monkeypatch):
        import webui.api.validation as validation_mod
        from sotd.match.tools import proposal_links
        from sotd.store_feeds.client import Response

        validation_mod._link_checks.clear()
        page = Response(200, "<title>Cerulean Soap</title>")
        monkeypatch.setattr(proposal_links, "_open", lambda url: page)
        TestProposalLinks.set_proposal(
            tmp_data_dir, comment_id="own", source_url="https://x.example/cerulean"
        )
        (tmp_data_dir / "correct_matches").mkdir(exist_ok=True)
        (tmp_data_dir / "correct_matches" / "soap.yaml").write_text(
            "House of Mammoth:\n  Tobacconist:\n  - mammoth tobacconist\n"
        )
        (tmp_data_dir / "matched").mkdir()
        texts = {"own": "Mammoth - Cerulean", "b": "mammoth tobacconist", "c": "Other - Thing"}
        data = [
            {"id": id_, "soap": {"original": text, "normalized": text}}
            for id_, text in texts.items()
        ]
        (tmp_data_dir / "matched" / "2026-02.json").write_text(json.dumps({"data": data}))
        self.client, self.dir = client, tmp_data_dir

    def post(self, action, **edits):
        proposal = {
            "type": "new_scent",
            "field": "soap",
            "brand": "House of Mammoth",
            "model": "Cerulean",
            "patterns": ["mammoth.*cerulean"],
        }
        body = {"month": "2026-02", "proposal_index": 0, "edited_proposal": proposal | edits}
        return self.client.post(f"/api/validation/{action}", json=body)

    def catalog(self):
        return (self.dir / "soaps.yaml").read_text()

    def test_preview_shows_the_entry_and_changes_nothing(self):
        before = self.catalog()
        result = self.post("preview-entry", model="Cerulean (Sky)", format="Cream").json()
        assert result["entry"].splitlines() == [
            "    Cerulean (Sky): # https://x.example/cerulean",
            "      format: Cream",
            "      patterns:",
            "      - mammoth.*cerulean",
        ]
        assert result["own_post"] == {"text": "Mammoth - Cerulean", "matches": True}
        assert [(r["text"], r["after"], r["result"]) for r in result["posts"]] == [
            ("Mammoth - Cerulean", "House of Mammoth - Cerulean (Sky)", "matches")
        ]
        assert result["confirmed_others"] == []
        assert self.catalog() == before

    def test_preview_shows_what_a_broad_pattern_also_fits(self):
        result = self.post("preview-entry", patterns=["mammoth"]).json()
        kept = [r for r in result["posts"] if r["result"] == "kept"]
        assert [(r["text"], r["after"]) for r in kept] == [
            ("mammoth tobacconist", "House of Mammoth - Tobacconist")
        ]
        assert result["confirmed_others"] == [
            {"text": "mammoth tobacconist", "soap": "House of Mammoth - Tobacconist"}
        ]

    def test_preview_shows_when_its_own_post_does_not_match(self):
        result = self.post("preview-entry", patterns=["mammoth.*azure"]).json()
        assert result["own_post"]["matches"] is False

    def test_preview_marks_a_new_brand_and_an_existing_soap(self):
        assert self.post("preview-entry", brand="Mammut").json()["new_brand"] is True
        result = self.post("preview-entry", model="tobacconist").json()
        assert result["in_catalog"] is True and result["entry"] == ""

    @pytest.mark.parametrize("action", ["preview-entry", "accept-proposal"])
    @pytest.mark.parametrize(
        "edits",
        [{"patterns": ["mammoth(("]}, {"patterns": ["x*"]}, {"patterns": [" "]}, {"model": " "}],
    )
    def test_bad_entries_are_refused(self, action, edits):
        before = self.catalog()
        resp = self.post(action, **edits)
        assert resp.status_code == 400 and resp.json()["detail"]
        assert self.catalog() == before

    def test_accept_writes_what_the_preview_showed(self):
        edits = {"model": "Cerulean (Sky)", "patterns": ["mammoth.*cerulean", "mammoth.*sky"]}
        entry = self.post("preview-entry", **edits).json()["entry"]
        assert self.post("accept-proposal", **edits).status_code == 200
        assert entry in self.catalog() and "- mammoth.*sky" in entry
        saved = json.loads((self.dir / "proposed" / "2026-02.json").read_text())["proposals"][0]
        assert (saved["model"], saved["patterns"]) == (edits["model"], edits["patterns"])

    def test_new_pattern_goes_to_the_scent_whatever_its_case(self):
        edits = {"type": "new_pattern", "model": "tobacconist", "patterns": ["mammoth.*tobac"]}
        entry = self.post("preview-entry", **edits).json()["entry"]
        assert entry.strip() == "- mammoth.*tobac"

    def test_new_pattern_with_another_name_adds_a_soap(self):
        edits = {"type": "new_pattern", "brand": "Mammut", "model": "Azure"}
        result = self.post("preview-entry", **edits).json()
        assert result["new_brand"] is True and "Mammut:" in result["entry"]

    def test_preview_sees_a_catalog_changed_since_the_last_one(self):
        self.post("preview-entry")
        catalog = self.dir / "soaps.yaml"
        entry = "    Azure:\n      patterns:\n      - mammoth.*cerul\n"
        catalog.write_text(
            self.catalog().replace("    Tobacconist:\n", entry + "    Tobacconist:\n")
        )
        (post,) = self.post("preview-entry").json()["posts"]
        assert post["before"] == "House of Mammoth - Azure"


def test_a_catalog_problem_is_only_a_warning(client, tmp_data_dir):
    TestProposalLinks.set_proposal(
        tmp_data_dir, type="catalog_problem", warning="Misspelled", source_url="https://x.example/a"
    )
    before = (tmp_data_dir / "soaps.yaml").read_text()
    checks = client.get("/api/validation/link-checks/2026-02?field=soap").json()["checks"]
    assert checks == {}
    body = {"month": "2026-02", "proposal_index": 0}
    assert client.post("/api/validation/accept-proposal", json=body).status_code == 400
    assert (tmp_data_dir / "soaps.yaml").read_text() == before
    assert client.post("/api/validation/reject-proposal", json=body).status_code == 200
