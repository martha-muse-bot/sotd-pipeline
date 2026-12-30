"""Validation router — endpoints for reviewing agent validation output.

Serves verified matches and catalog change proposals produced by the
match validation agent, and handles accept/reject actions from the WebUI.
"""

import json
import logging
import re
import threading
from dataclasses import asdict
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from sotd.match.tools.proposal_links import (
    LinkCheck,
    add_listings,
    check_links,
    https_url,
    in_catalog,
)

from .catalog_updater import CatalogUpdater
from .entry_preview import clean_patterns, preview_entry
from .queue_manager import QueueManager

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Module-level state (configured at startup via configure())
# ---------------------------------------------------------------------------
_data_dir: Optional[Path] = None
_catalog_updater: Optional[CatalogUpdater] = None

# Links already opened, by brand, model and address
_link_checks: Dict[tuple[str, str, str], LinkCheck] = {}

# Only one request at a time may change the proposal files and catalogs
_write_lock = threading.Lock()


def _one_at_a_time(endpoint):
    @wraps(endpoint)
    def locked(*args, **kwargs):
        with _write_lock:
            return endpoint(*args, **kwargs)

    return locked


VALID_FIELDS = {"razor", "blade", "brush", "soap"}
MONTH_RE = re.compile(r"^\d{4}-\d{2}$")


def configure(data_dir: Path) -> None:
    """Set the data directory. Called from main.py during startup."""
    global _data_dir, _catalog_updater
    _data_dir = Path(data_dir)
    _catalog_updater = CatalogUpdater(_data_dir)
    logger.info(f"Validation router configured with data_dir={_data_dir}")


def _get_data_dir() -> Path:
    if _data_dir is None:
        raise RuntimeError("Validation router not configured — call configure() first")
    return _data_dir


def _get_catalog_updater() -> CatalogUpdater:
    if _catalog_updater is None:
        raise RuntimeError("Validation router not configured — call configure() first")
    return _catalog_updater


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------
class AcceptProposalRequest(BaseModel):
    month: str = Field(..., description="Month in YYYY-MM format")
    proposal_index: int = Field(..., ge=0, description="Index of the proposal in the file")
    edited_proposal: Optional[Dict[str, Any]] = Field(
        default=None, description="Optionally edited proposal to apply instead of the original"
    )


class PreviewEntryRequest(AcceptProposalRequest):
    """The same request as accepting, so that both apply the same entry."""


class RejectProposalRequest(BaseModel):
    month: str = Field(..., description="Month in YYYY-MM format")
    proposal_index: int = Field(..., ge=0, description="Index of the proposal in the file")
    reason: Optional[str] = Field(default=None, description="Optional rejection reason")


class UpdateLinkRequest(BaseModel):
    month: str = Field(..., description="Month in YYYY-MM format")
    proposal_index: int = Field(..., ge=0, description="Index of the proposal in the file")
    source_url: str = Field(..., description="Web address that shows the product")


class BulkApproveRequest(BaseModel):
    field: str = Field(..., description="Field type (razor, blade, brush, soap)")
    matches: List[Dict[str, Any]] = Field(
        ..., description="List of matches with original and matched data"
    )


class ActionResponse(BaseModel):
    success: bool
    message: str
    operation_id: Optional[str] = None
    status_url: Optional[str] = None


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------
router = APIRouter(prefix="/api/validation", tags=["validation"])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _load_json(path: Path) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_json(path: Path, data: Any) -> None:
    tmp = path.with_suffix(".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        tmp.replace(path)
    except Exception:
        if tmp.exists():
            tmp.unlink()
        raise


def _collect_months(data_dir: Path) -> List[str]:
    """Gather unique YYYY-MM values from verified/ and proposed/ directories."""
    months: set[str] = set()
    for subdir in ("verified", "proposed"):
        d = data_dir / subdir
        if d.is_dir():
            for f in d.glob("*.json"):
                stem = f.stem
                if MONTH_RE.match(stem):
                    months.add(stem)
    return sorted(months, reverse=True)


# ---------------------------------------------------------------------------
# GET endpoints
# ---------------------------------------------------------------------------
def _mark_soaps_in_catalog(proposals: List[Dict[str, Any]]) -> None:
    """Set ``_in_catalog`` on pending new scents; it is never saved."""
    pending = [p for p in proposals if p.get("type") == "new_scent" and not p.get("_status")]
    if not pending:
        return
    catalog = _get_catalog_updater()._load_catalog("soap")
    for p in pending:
        p["_in_catalog"] = in_catalog(catalog, p.get("brand") or "", p.get("model") or "")


def _check(proposals: List[Dict[str, Any]], refresh: bool = False) -> List[LinkCheck]:
    """Check the proposals' links, opening those already opened only on ``refresh``."""
    keys = [
        (p.get("brand") or "", p.get("model") or "", p.get("source_url") or "") for p in proposals
    ]
    due = [i for i, key in enumerate(keys) if refresh or key not in _link_checks]
    unchecked = [proposals[i] for i in due]
    for i, check in zip(due, add_listings(_get_data_dir(), unchecked, check_links(unchecked))):
        _link_checks[keys[i]] = check
    return [_link_checks[key] for key in keys]


def _proof_link(*versions: Dict[str, Any]) -> str:
    """The link that confirms a new soap under its proposed or edited name, if any."""
    for proposal in versions:
        try:
            url = _check([proposal])[0].proof((proposal.get("source_url") or "").strip())
        except Exception:
            logger.exception("Could not check the link of %s", proposal.get("model"))
            continue
        if url:
            return url
    return ""


def _soap_to_apply(proposal: Dict[str, Any], edited: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """A soap proposal with the reviewer's edits, checked and ready for the catalog."""
    soap = proposal | (edited or {})
    if edited and "patterns" not in edited and "suggested_pattern" in edited:
        soap.pop("patterns", None)
    for key, label in (("brand", "brand"), ("model", "scent")):
        soap[key] = " ".join(str(soap.get(key) or "").split())
        if not soap[key]:
            raise HTTPException(status_code=400, detail=f"Enter a {label} name")
    patterns = soap.get("patterns") or (soap.get("suggested_entry") or {}).get("patterns")
    try:
        soap["patterns"] = clean_patterns(patterns or [soap.get("suggested_pattern")])
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    soap["suggested_pattern"] = soap["patterns"][0]
    if soap["type"] != "new_pattern":
        soap["type"] = "new_scent"
    elif names := _get_catalog_updater().soap_names(soap["brand"], soap["model"]):
        soap["brand"], soap["model"] = names
    else:
        soap["type"] = "new_scent"
    return soap


def _pending_proposal(month: str, index: int) -> tuple[Path, Dict[str, Any], Dict[str, Any]]:
    """A month's proposal file, its content and one proposal that is still to be reviewed."""
    path = _get_data_dir() / "proposed" / f"{month}.json"
    if not MONTH_RE.match(month) or not path.exists():
        raise HTTPException(status_code=404, detail=f"Proposed file not found for {month}")
    data = _load_json(path)
    proposals = data.get("proposals") or []
    if index >= len(proposals):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid proposal_index {index} — file has {len(proposals)} proposals",
        )
    if status := proposals[index].get("_status"):
        raise HTTPException(status_code=409, detail=f"Proposal {index} is already {status}")
    return path, data, proposals[index]


@router.get("/verified/{month}")
async def get_verified(month: str):
    """Load verified matches for a given month."""
    data_dir = _get_data_dir()
    path = data_dir / "verified" / f"{month}.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Verified file not found for {month}")
    return _load_json(path)


@router.get("/proposed/{month}")
async def get_proposed(month: str):
    """Load proposed catalog changes for a given month."""
    data_dir = _get_data_dir()
    path = data_dir / "proposed" / f"{month}.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Proposed file not found for {month}")
    data = _load_json(path)
    if isinstance(data, dict):
        _mark_soaps_in_catalog(data.get("proposals") or [])
    return data


@router.get("/link-checks/{month}")
def get_link_checks(month: str, field: str, refresh: bool = False):
    """Open the links of a month's pending proposals, each once until ``refresh``.

    Returns the checks by proposal index.
    """
    data_dir = _get_data_dir()
    path = data_dir / "proposed" / f"{month}.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Proposed file not found for {month}")
    proposals = _load_json(path).get("proposals") or []
    _mark_soaps_in_catalog(proposals)
    pending = {
        index: p
        for index, p in enumerate(proposals)
        if p.get("field") == field
        and not p.get("_status")
        and not p.get("_in_catalog")
        and p.get("type") != "catalog_problem"
        and (p.get("source_url") or p.get("type") != "new_pattern")
    }
    checks = _check(list(pending.values()), refresh)
    return {"checks": {index: asdict(check) for index, check in zip(pending, checks)}}


@router.get("/months")
async def get_months():
    """List months that have agent validation data."""
    data_dir = _get_data_dir()
    return {"months": _collect_months(data_dir)}


# ---------------------------------------------------------------------------
# POST endpoints
# ---------------------------------------------------------------------------
@router.post("/accept-proposal", response_model=ActionResponse)
@_one_at_a_time
def accept_proposal(request: AcceptProposalRequest):
    """Accept a proposal — apply it to the catalog via CatalogUpdater."""
    updater = _get_catalog_updater()
    path, data, proposal = _pending_proposal(request.month, request.proposal_index)

    if proposal.get("type") == "catalog_problem":
        raise HTTPException(status_code=400, detail="Fix this in the catalog, then dismiss it")
    message = "Proposal accepted and applied to catalog"
    try:
        if proposal.get("field") == "soap":
            soap = _soap_to_apply(proposal, request.edited_proposal)
            name = f"{soap['brand']} - {soap['model']}"
            is_new = soap["type"] == "new_scent"
            if is_new and updater.has_soap_scent(soap["brand"], soap["model"]):
                message = f"{name} was already in the catalog; nothing was added"
            else:
                updater.apply_soap(soap, _proof_link(proposal, soap) if is_new else "")
                message = f"Added {name} to the catalog"
                if not is_new:
                    message = f"Added a pattern to {name}"
            for key in ("brand", "model", "suggested_pattern", "patterns", "format"):
                if key in soap:
                    proposal[key] = soap[key]
        else:
            updater.apply_proposal(request.edited_proposal or proposal)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to apply proposal: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to apply proposal: {e}")

    proposal["_status"] = "accepted"
    proposal["_accepted_at"] = datetime.now(timezone.utc).isoformat()
    _save_json(path, data)

    return ActionResponse(success=True, message=message)


@router.post("/preview-entry")
def get_entry_preview(request: PreviewEntryRequest):
    """Show what accepting a soap would add and which posts it would match; saves nothing."""
    _, _, proposal = _pending_proposal(request.month, request.proposal_index)
    if proposal.get("field") != "soap":
        raise HTTPException(status_code=400, detail="Only soaps can be previewed")
    soap = _soap_to_apply(proposal, request.edited_proposal)
    link = _proof_link(proposal, soap) if soap["type"] == "new_scent" else ""
    return preview_entry(_get_data_dir(), request.month, soap, link)


@router.post("/update-link", response_model=ActionResponse)
@_one_at_a_time
def update_link(request: UpdateLinkRequest):
    """Replace the link that a pending proposal cites."""
    url = request.source_url.strip()
    if not https_url(url):
        raise HTTPException(status_code=400, detail="Enter a full address starting with https://")
    path = _get_data_dir() / "proposed" / f"{request.month}.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Proposed file not found for {request.month}")
    data = _load_json(path)
    proposals = data.get("proposals") or []
    if request.proposal_index >= len(proposals):
        raise HTTPException(status_code=400, detail="Invalid proposal_index")
    if proposals[request.proposal_index].get("_status"):
        raise HTTPException(status_code=409, detail="Proposal is already reviewed")
    proposals[request.proposal_index]["source_url"] = url
    _save_json(path, data)
    return ActionResponse(success=True, message="Link replaced")


@router.post("/reject-proposal", response_model=ActionResponse)
@_one_at_a_time
def reject_proposal(request: RejectProposalRequest):
    """Reject a proposal — record to rejections file and mark in proposed file."""
    data_dir = _get_data_dir()

    # Load proposed file
    proposed_path = data_dir / "proposed" / f"{request.month}.json"
    if not proposed_path.exists():
        raise HTTPException(status_code=404, detail=f"Proposed file not found for {request.month}")

    proposed_data = _load_json(proposed_path)
    proposals = proposed_data.get("proposals", [])

    if request.proposal_index >= len(proposals):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid proposal_index {request.proposal_index} — file has {len(proposals)} proposals",
        )

    proposal = proposals[request.proposal_index]

    # Check if already actioned
    if proposal.get("_status") in ("accepted", "rejected"):
        raise HTTPException(
            status_code=409,
            detail=f"Proposal {request.proposal_index} is already {proposal['_status']}",
        )

    now = datetime.now(timezone.utc).isoformat()

    # Append to rejections file
    rejections_path = data_dir / "validation" / "rejections.json"
    rejections_path.parent.mkdir(parents=True, exist_ok=True)

    if rejections_path.exists():
        rejections = _load_json(rejections_path)
    else:
        rejections = []

    rejection_record = {
        "month": request.month,
        "proposal_index": request.proposal_index,
        "proposal": proposal,
        "reason": request.reason,
        "rejected_at": now,
    }
    rejections.append(rejection_record)
    _save_json(rejections_path, rejections)

    # Mark as rejected in the proposed file
    proposals[request.proposal_index]["_status"] = "rejected"
    proposals[request.proposal_index]["_rejected_at"] = now
    proposed_data["proposals"] = proposals
    _save_json(proposed_path, proposed_data)

    return ActionResponse(success=True, message="Proposal rejected")


@router.post("/bulk-approve", response_model=ActionResponse)
async def bulk_approve(request: BulkApproveRequest):
    """Bulk approve verified matches — delegates to QueueManager for correct_matches writes."""
    if request.field not in VALID_FIELDS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid field '{request.field}'. Must be one of: {', '.join(sorted(VALID_FIELDS))}",
        )

    if not request.matches:
        raise HTTPException(status_code=400, detail="No matches provided")

    data_dir = _get_data_dir()

    correct_matches_path = data_dir / "correct_matches"
    queue_manager = QueueManager(correct_matches_path)

    try:
        operation_id = queue_manager.add_operation("mark_correct", request.field, request.matches)
        status_url = f"/api/analysis/operation-status/{operation_id}"

        return ActionResponse(
            success=True,
            message="Bulk approve operation queued",
            operation_id=operation_id,
            status_url=status_url,
        )
    except Exception as e:
        logger.error(f"Failed to queue bulk-approve operation: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to queue operation: {e}")
