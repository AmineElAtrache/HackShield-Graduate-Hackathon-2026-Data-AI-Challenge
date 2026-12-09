"""Serve the organizer's synthetic claims through FastAPI."""

import os
import re
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from . import intake, store
from .arbiter import Evidence
from .contracts import (
    DraftLetterResponse,
    DecisionResponse,
    FixtureClaimRequest,
    FixtureClaimResponse,
    FixtureNotFoundResponse,
    HealthResponse,
    ReviewActionRequest,
    ReviewQueueResponse,
    SavedClaimResponse,
    UploadClaimRequest,
    UploadedClaimResponse,
)
from .documents import DocumentError, read_pdf_estimate
from .fixtures import Claim
from .letters import render_draft
from .model_gateway import ModelGatewayError, model_enabled
from .model_proposal import propose_decision
from .pipeline import PreparedEvaluation, UnknownFixtureError, get_fixture_claim, prepare_claim, prepare_uploaded_claim
from .verification_runner import VerifierUnavailable, verify_decision
from .verifier import VerificationError
from .vision import VisionResult, vision_evidence


DATA_ROOT = Path(__file__).resolve().parents[2] / "data"
RUNTIME_ROOT = Path(os.environ.get("VERICLAIM_RUNTIME_DIR", str(DATA_ROOT / "raw" / "vericlaim-runtime")))
VAULT_ROOT = RUNTIME_ROOT / "vault"
DB_PATH = RUNTIME_ROOT / "claims.sqlite3"
VERIFIER_MODE = os.environ.get("VERICLAIM_VERIFIER_MODE", "process")

app = FastAPI(
    title="VeriClaim",
    version="0.1.0",
    description="Evaluate a synthetic claim with its bundled estimate or an uploaded text-layer or scanned PDF.",
)


@app.get("/health")
def health() -> HealthResponse:
    """Report that the fixture API is running."""
    return HealthResponse(status="ok", profile="fixture")


@app.post(
    "/api/claims",
    responses={404: {"model": FixtureNotFoundResponse, "description": "Unknown fixture ID"}},
)
def evaluate_fixture(request: FixtureClaimRequest, response: Response) -> FixtureClaimResponse:
    """Run the shared CPU evaluator for a bundled fixture ID."""
    try:
        evaluation = prepare_claim(DATA_ROOT, request.fixture_id)
    except UnknownFixtureError:
        raise HTTPException(
            status_code=404,
            detail={"code": "fixture_not_found", "message": "Unknown synthetic claim ID."},
        ) from None
    validated = FixtureClaimResponse.model_validate(evaluation.result)
    _set_run_headers(response, _verify_and_save(evaluation, validated))
    return validated


@app.post(
    "/api/claims/upload",
    responses={404: {"model": FixtureNotFoundResponse, "description": "Unknown fixture ID"}},
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["claim_json", "estimate"],
                        "properties": {
                            "claim_json": {
                                "type": "string",
                                "example": '{"fixture_id":"CLM-SYN-001"}',
                                "description": (
                                    "Selects the bundled claim. Set vision_run_id and "
                                    "vision_attachment_id when supplying vision_json."
                                ),
                            },
                            "estimate": {"type": "string", "format": "binary"},
                            "vision_json": {
                                "type": "string",
                                "description": "Optional VisionResult v1 JSON from the external specialist.",
                            },
                        },
                    }
                }
            },
        }
    },
)
async def upload_estimate(request: Request, response: Response) -> UploadedClaimResponse:
    """Evaluate a fixture using an uploaded estimate and optional vision evidence."""
    intake.check_upload_envelope(request)
    async with request.form(
        max_files=1, max_fields=2, max_part_size=intake.MAX_VISION_JSON_BYTES,
    ) as form:
        claim_json = form.get("claim_json")
        estimate = form.get("estimate")
        vision_json = form.get("vision_json")
        if (
            set(form) - {"claim_json", "estimate", "vision_json"}
            or len(form.multi_items()) != len(form)
            or not isinstance(claim_json, str)
            or not isinstance(estimate, UploadFile)
            or (vision_json is not None and not isinstance(vision_json, str))
        ):
            raise HTTPException(422, detail={"code": "invalid_upload_fields"})
        if len(claim_json.encode("utf-8")) > intake.MAX_CLAIM_JSON_BYTES:
            raise HTTPException(413, detail={"code": "claim_json_too_large"})
        try:
            selected = UploadClaimRequest.model_validate_json(claim_json)
        except ValidationError:
            raise HTTPException(422, detail={"code": "invalid_claim_json"}) from None
        vision = _read_vision(selected, vision_json)
        try:
            claim = await run_in_threadpool(get_fixture_claim, DATA_ROOT, selected.fixture_id)
        except UnknownFixtureError:
            raise HTTPException(
                404, detail={"code": "fixture_not_found", "message": "Unknown synthetic claim ID."},
            ) from None

        content = await estimate.read(intake.MAX_PDF_BYTES + 1)
        result, run_id = await run_in_threadpool(_evaluate_pdf, claim, content, estimate.content_type, vision)
    _set_run_headers(response, run_id)
    return result


def _set_run_headers(response: Response, run_id: str) -> None:
    response.headers["X-Run-Id"] = run_id
    response.headers["Location"] = f"/api/claims/{run_id}"


def _verify_and_save(
    evaluation: PreparedEvaluation, response: FixtureClaimResponse,
    model_stages: dict[str, str] | None = None,
) -> str:
    run_id = uuid4().hex
    result = response.model_dump(mode="json")
    stages = dict(model_stages or {})
    try:
        public_evidence = result["evidence_store"]
        if (
            public_evidence["claim_id"] != evaluation.snapshot.claim_id
            or public_evidence["evidences"] != [asdict(entry) for entry in evaluation.snapshot.evidences]
        ):
            raise VerificationError("evidence_mismatch")
        baseline = result["decision"]
        receipt = None
        if model_enabled():
            try:
                candidate = propose_decision(
                    run_id, evaluation.snapshot, evaluation.contract_sha256, baseline,
                )
                candidate = DecisionResponse.model_validate(candidate).model_dump(mode="json")
                receipt = verify_decision(
                    run_id, evaluation.snapshot, evaluation.contract_sha256, candidate,
                    mode=VERIFIER_MODE,
                )
            except ModelGatewayError as exc:
                stages["proposal"] = exc.code
            except (VerificationError, ValidationError):
                stages["proposal"] = "verification_rejected"
            else:
                response.decision = DecisionResponse.model_validate(candidate)
                result["decision"] = candidate
                stages["proposal"] = "verified"
        if receipt is None:
            receipt = verify_decision(
                run_id, evaluation.snapshot, evaluation.contract_sha256, baseline, mode=VERIFIER_MODE,
            )
    except VerificationError:
        raise HTTPException(500, detail={"code": "verification_rejected"}) from None
    except VerifierUnavailable:
        raise HTTPException(503, detail={"code": "verifier_unavailable"}) from None
    saved = {**result, "verification": receipt}
    if stages:
        saved["model_stages"] = stages
    return store.save_run(DB_PATH, saved, run_id=run_id)


def _get_run(run_id: str) -> SavedClaimResponse:
    result = store.get_run(DB_PATH, run_id)
    if result is None:
        raise HTTPException(404, detail={"code": "run_not_found"})
    return SavedClaimResponse.model_validate(result)


@app.get("/api/claims/{run_id}")
def claim_detail(run_id: str) -> SavedClaimResponse:
    """Read a saved decision, evidence snapshot and current review state."""
    return _get_run(run_id)


@app.get("/api/reviews")
def review_queue() -> ReviewQueueResponse:
    """List cases routed to human or fraud review."""
    return ReviewQueueResponse.model_validate({"reviews": store.list_reviews(DB_PATH)})


@app.post("/api/reviews/{run_id}/actions")
def review_action(run_id: str, request: ReviewActionRequest) -> SavedClaimResponse:
    """Request more evidence and append a local demo audit event."""
    try:
        result = store.request_more_evidence(DB_PATH, run_id, request.expected_revision, request.reason)
    except store.ReviewNotFound:
        raise HTTPException(404, detail={"code": "review_not_found"}) from None
    except store.ReviewConflict:
        raise HTTPException(409, detail={"code": "review_conflict"}) from None
    return SavedClaimResponse.model_validate(result)


@app.get("/api/claims/{run_id}/letter")
def draft_letter(run_id: str) -> DraftLetterResponse:
    saved = _get_run(run_id)
    return DraftLetterResponse(draft=render_draft(saved.decision.model_dump()))


@app.get("/api/claims/{run_id}/attachments/{attachment_id}")
def download_estimate(run_id: str, attachment_id: str) -> FileResponse:
    saved = _get_run(run_id)
    if (
        saved.document is None
        or saved.document.attachment_id != attachment_id
        or not re.fullmatch(r"att-[0-9a-f]{32}", attachment_id)
    ):
        raise HTTPException(404, detail={"code": "attachment_not_found"})
    path = VAULT_ROOT / f"{attachment_id}.pdf"
    if not path.is_file():
        raise HTTPException(404, detail={"code": "attachment_not_found"})
    return FileResponse(
        path, media_type="application/pdf", filename="estimate.pdf",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
    )


def _read_vision(claim: UploadClaimRequest, vision_json: str | None) -> Evidence | None:
    if vision_json is None:
        if claim.vision_run_id is not None or claim.vision_attachment_id is not None:
            raise HTTPException(422, detail={"code": "missing_vision_result"})
        return None
    try:
        result = VisionResult.model_validate_json(vision_json)
    except ValidationError:
        raise HTTPException(422, detail={"code": "invalid_vision_result"}) from None
    if (result.run_id, result.attachment_id) != (claim.vision_run_id, claim.vision_attachment_id):
        raise HTTPException(422, detail={"code": "vision_reference_mismatch"})
    return vision_evidence(result)


def _evaluate_pdf(
    claim: Claim, content: bytes, content_type: str | None, vision: Evidence | None,
) -> tuple[UploadedClaimResponse, str]:
    attachment_id, path = intake.store_pdf(VAULT_ROOT, content, content_type)
    reason = None
    model_stages: dict[str, str] = {}
    try:
        estimate = read_pdf_estimate(path, attachment_id=attachment_id, model_stages=model_stages)
    except DocumentError as exc:
        reason = exc.code
        estimate = None

    try:
        evaluation = prepare_uploaded_claim(DATA_ROOT, claim, estimate, reason, vision)
        result = UploadedClaimResponse.model_validate({
            **evaluation.result,
            "document": {
                "attachment_id": attachment_id,
                "status": "needs_review" if reason else "extracted",
                "reason": reason,
            },
        })
        return result, _verify_and_save(evaluation, result, model_stages)
    except Exception:
        path.unlink(missing_ok=True)
        raise
