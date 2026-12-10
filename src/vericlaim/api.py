"""Serve the organizer's synthetic claims through FastAPI."""

import os
import re
from collections.abc import Callable
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from . import intake, retrieval, store
from .arbiter import Evidence
from .audio import MAX_AUDIO_BYTES, recheck_arabic_statement, statement_evidence, transcribe
from .contracts import (
    EstimateCorrection,
    DraftLetterResponse,
    DecisionResponse,
    DocumentIntakeResponse,
    FixtureClaimRequest,
    FixtureClaimResponse,
    FixtureNotFoundResponse,
    HealthResponse,
    ReviewActionRequest,
    ReviewQueueResponse,
    SavedClaimResponse,
    UploadClaimRequest,
    UploadedClaimResponse,
    VoiceDateCheck,
)
from .documents import DocumentError, read_pdf_estimate
from .fixtures import Claim
from .letters import render_draft
from .model_gateway import ModelGatewayError, capture_calls, current_calls, model_enabled
from .model_proposal import propose_decision
from .pipeline import (
    PreparedEvaluation, UnknownFixtureError, bind_snapshot, get_fixture_claim, prepare_claim, prepare_uploaded_claim,
)
from .semantic_assessment import assess_claim, assessment_enabled
from .verification_runner import VerifierUnavailable, verify_decision
from .verifier import VerificationError, canonical_digest, make_request
from .vision import VisionResult, vision_evidence


DATA_ROOT = Path(os.environ.get("VERICLAIM_DATA_ROOT") or Path(__file__).resolve().parents[2] / "data").resolve()
RUNTIME_ROOT = Path(os.environ.get("VERICLAIM_RUNTIME_DIR", str(DATA_ROOT / "raw" / "vericlaim-runtime")))
VAULT_ROOT = RUNTIME_ROOT / "vault"
DB_PATH = RUNTIME_ROOT / "claims.sqlite3"
VERIFIER_MODE = os.environ.get("VERICLAIM_VERIFIER_MODE", "process")

app = FastAPI(
    title="VeriClaim",
    version="0.1.0",
    description="Evaluate a synthetic claim with fixture evidence, an uploaded estimate or a photo and vision result.",
)


@app.get("/health")
def health() -> HealthResponse:
    """Report that the fixture API is running."""
    return HealthResponse(status="ok", profile="fixture")


@app.post(
    "/api/claims",
    responses={404: {"model": FixtureNotFoundResponse, "description": "Unknown fixture ID"}},
)
def evaluate_fixture(payload: FixtureClaimRequest, request: Request, response: Response) -> FixtureClaimResponse:
    """Run the shared CPU evaluator for a bundled fixture ID."""
    def evaluate(reservation):
        try:
            evaluation = prepare_claim(DATA_ROOT, payload.fixture_id)
        except UnknownFixtureError:
            raise HTTPException(
                status_code=404,
                detail={"code": "fixture_not_found", "message": "Unknown synthetic claim ID."},
            ) from None
        validated = FixtureClaimResponse.model_validate(evaluation.result)
        with capture_calls():
            return validated, _verify_and_save(evaluation, validated, reservation=reservation)

    validated, run_id = _idempotent_intake(
        _intake_key(request), canonical_digest(["fixture", payload.fixture_id]), FixtureClaimResponse, evaluate,
    )
    _set_run_headers(response, run_id)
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
                        "required": ["claim_json"],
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
                            "photo": {
                                "type": "string",
                                "format": "binary",
                                "description": "JPEG, PNG or WebP. Supply an estimate, a photo, or both.",
                            },
                            "vision_json": {
                                "type": "string",
                                "description": "Optional VisionResult v1 JSON from the external specialist.",
                            },
                            "audio": {
                                "type": "string",
                                "format": "binary",
                                "description": (
                                    "Claimant voice note: mono 16-bit PCM WAV at 16 or 24 kHz, at most "
                                    "120 seconds. Synthetic recordings only."
                                ),
                            },
                        },
                    }
                }
            },
        }
    },
)
async def upload_evidence(request: Request, response: Response) -> UploadedClaimResponse:
    """Evaluate a fixture with a replacement estimate, a photo, or both."""
    intake.check_upload_envelope(request)
    key = _intake_key(request)
    async with request.form(
        max_files=3, max_fields=2, max_part_size=intake.MAX_VISION_JSON_BYTES,
    ) as form:
        claim_json = form.get("claim_json")
        estimate = form.get("estimate")
        photo = form.get("photo")
        audio = form.get("audio")
        vision_json = form.get("vision_json")
        if (
            set(form) - {"claim_json", "estimate", "photo", "audio", "vision_json"}
            or len(form.multi_items()) != len(form)
            or not isinstance(claim_json, str)
            or (estimate is None and photo is None and audio is None)
            or (estimate is not None and not isinstance(estimate, UploadFile))
            or (photo is not None and not isinstance(photo, UploadFile))
            or (audio is not None and not isinstance(audio, UploadFile))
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
        if vision is not None and vision.image_sha256 is not None and photo is None:
            raise HTTPException(422, detail={"code": "vision_photo_required"})
        try:
            claim = await run_in_threadpool(get_fixture_claim, DATA_ROOT, selected.fixture_id)
        except UnknownFixtureError:
            raise HTTPException(
                404, detail={"code": "fixture_not_found", "message": "Unknown synthetic claim ID."},
            ) from None

        estimate_file = (await estimate.read(intake.MAX_PDF_BYTES + 1), estimate.content_type) if estimate else None
        photo_file = (await photo.read(intake.MAX_PHOTO_BYTES + 1), photo.content_type) if photo else None
        audio_file = (await audio.read(MAX_AUDIO_BYTES + 1), audio.content_type) if audio else None
        fingerprint = canonical_digest([
            "upload", selected.model_dump(mode="json"), vision.model_dump(mode="json") if vision else None,
            *([sha256(file[0]).hexdigest(), file[1]] if file else None
              for file in (estimate_file, photo_file, audio_file)),
        ]) if key is not None else ""

        def evaluate(reservation):
            return _evaluate_upload(
                claim, estimate_file, photo_file, vision, audio_file=audio_file, reservation=reservation,
            )

        result, run_id = await run_in_threadpool(_idempotent_intake, key, fingerprint, UploadedClaimResponse, evaluate)
    _set_run_headers(response, run_id)
    return result


def _set_run_headers(response: Response, run_id: str) -> None:
    response.headers["X-Run-Id"] = run_id
    response.headers["Location"] = f"/api/claims/{run_id}"


def _intake_key(request: Request) -> str | None:
    values = request.headers.getlist("Idempotency-Key")
    if not values:
        return None
    if len(values) != 1 or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", values[0]):
        raise HTTPException(422, detail={"code": "invalid_idempotency_key"})
    return values[0]


def _idempotent_intake[Result: FixtureClaimResponse](
    key: str | None, fingerprint: str, response_model: type[Result],
    evaluate: Callable[[store.IntakeReservation | None], tuple[Result, str]],
) -> tuple[Result, str]:
    reservation = None
    try:
        if key is not None:
            reserved = store.reserve_intake(DB_PATH, key, fingerprint)
            if isinstance(reserved, str):
                return response_model.model_validate(store.get_run(DB_PATH, reserved)), reserved
            reservation = reserved
        return evaluate(reservation)
    except Exception as exc:
        if reservation is not None:
            store.abandon_intake(DB_PATH, reservation)
        if isinstance(exc, store.IntakeConflict):
            retry = {"Retry-After": "1"} if str(exc) == "intake_in_progress" else None
            raise HTTPException(409, detail={"code": str(exc)}, headers=retry) from None
        raise


def _verify_and_save(
    evaluation: PreparedEvaluation, response: FixtureClaimResponse,
    model_stages: dict[str, str] | None = None,
    correction: tuple[str, int, str] | None = None,
    reservation: store.IntakeReservation | None = None,
) -> str:
    run_id = uuid4().hex
    result = response.model_dump(mode="json")
    stages = dict(model_stages or {})
    assessment = None
    rejection = None
    retrieval_report = None
    try:
        public_evidence = result["evidence_store"]
        if (
            public_evidence["claim_id"] != evaluation.snapshot.claim_id
            or public_evidence["evidences"] != [asdict(entry) for entry in evaluation.snapshot.evidences]
            or bind_snapshot(public_evidence, evaluation.contract_sha256, evaluation.snapshot.profile)
            != evaluation.snapshot.snapshot_id
        ):
            raise VerificationError("evidence_mismatch")
        baseline = result["decision"]
        receipt = None
        approved_clauses = None
        if model_enabled() and (method := retrieval.retrieval_method()):
            projection = make_request(
                run_id, evaluation.snapshot, evaluation.contract_sha256, baseline,
            )["snapshot"]
            approved_clauses, retrieval_report = retrieval.select_clauses(
                evaluation.snapshot, projection, baseline, method,
            )
            stages["retrieval"] = retrieval_report.status
        if model_enabled():
            try:
                candidate = propose_decision(
                    run_id, evaluation.snapshot, evaluation.contract_sha256, baseline, approved_clauses,
                )
                candidate = DecisionResponse.model_validate(candidate).model_dump(mode="json")
                receipt = verify_decision(
                    run_id, evaluation.snapshot, evaluation.contract_sha256, candidate,
                    mode=VERIFIER_MODE,
                )
            except ModelGatewayError as exc:
                stages["proposal"] = exc.code
            except (VerificationError, ValidationError) as exc:
                rejection = exc.code if isinstance(exc, VerificationError) else "invalid_decision_schema"
                stages["proposal"] = "verification_rejected"
            else:
                response.decision = DecisionResponse.model_validate(candidate)
                result["decision"] = candidate
                stages["proposal"] = "verified"
        if receipt is None:
            receipt = verify_decision(
                run_id, evaluation.snapshot, evaluation.contract_sha256, baseline, mode=VERIFIER_MODE,
            )
        if model_enabled() and assessment_enabled():
            try:
                assessment = assess_claim(
                    run_id, evaluation.snapshot, evaluation.contract_sha256, baseline, approved_clauses,
                )
            except ModelGatewayError as exc:
                stages["contract"] = exc.code
            else:
                stages["contract"] = "grounded"
    except VerificationError:
        raise HTTPException(500, detail={"code": "verification_rejected"}) from None
    except VerifierUnavailable:
        raise HTTPException(503, detail={"code": "verifier_unavailable"}) from None
    saved = {**result, "verification": receipt}
    if retrieval_report is not None:
        saved["retrieval"] = retrieval_report.model_dump(mode="json")
    if assessment is not None:
        saved["semantic_assessment"] = assessment.model_dump(mode="json")
    if stages:
        saved["model_stages"] = stages
    if rejection:
        saved["proposal_rejection_reason"] = rejection
    if calls := current_calls():
        saved["model_calls"] = [call.model_dump(mode="json") for call in calls]
    return store.save_run(DB_PATH, saved, run_id=run_id, correction=correction, intake=reservation)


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


@app.post("/api/reviews/{run_id}/voice-date")
def check_voice_date(run_id: str, check: VoiceDateCheck) -> SavedClaimResponse:
    """Record a local reviewer's observation against a turn of the immutable saved run."""
    saved = _get_run(run_id)
    if saved.review is None:
        raise HTTPException(404, detail={"code": "review_not_found"})
    evidence = {item.evidence_id: item.attributes for item in saved.evidence_store.evidences}
    statement = evidence.get("ev-audio-statement", {})
    if saved.audio is None or check.turn_id not in statement.get("unclear_date_turn_ids", []):
        raise HTTPException(422, detail={"code": "turn_not_flagged"})
    turn = next(turn for turn in statement["turns"] if turn["turn_id"] == check.turn_id)
    form_date = evidence["ev-form-incident"]["incident_date"]
    if check.heard_date is None:
        finding = "Date still unclear."
    else:
        comparison = "matches" if check.heard_date.isoformat() == form_date else "conflicts with"
        finding = f"Heard {check.heard_date.isoformat()}, which {comparison} the form date {form_date}."
    reason = f"{saved.audio.attachment_id}, turn {check.turn_id} ({turn['start_ms']}–{turn['end_ms']} ms). {finding}"
    try:
        result = store.record_voice_date_check(DB_PATH, run_id, check.expected_revision, reason)
    except store.ReviewConflict:
        raise HTTPException(409, detail={"code": "review_conflict"}) from None
    return SavedClaimResponse.model_validate(result)


@app.post("/api/reviews/{run_id}/estimate")
async def replace_estimate(run_id: str, request: Request, response: Response) -> UploadedClaimResponse:
    intake.check_upload_envelope(request)
    async with request.form(max_files=1, max_fields=2, max_part_size=4096) as form:
        pdf = form.get("estimate")
        if (set(form) != {"expected_revision", "reason", "estimate"}
            or len(form.multi_items()) != 3 or not isinstance(pdf, UploadFile)):
            raise HTTPException(422, detail={"code": "invalid_correction"})
        try:
            correction = EstimateCorrection.model_validate({
                "expected_revision": form["expected_revision"], "reason": form["reason"],
            })
        except ValidationError:
            raise HTTPException(422, detail={"code": "invalid_correction"}) from None
        replacement = (await pdf.read(intake.MAX_PDF_BYTES + 1), pdf.content_type)

    def rerun():
        parent = _get_run(run_id)
        if (parent.review is None or parent.review.status != "evidence_requested"
            or parent.review.revision != correction.expected_revision):
            raise store.ReviewConflict(run_id)
        try:
            claim = get_fixture_claim(DATA_ROOT, parent.decision.claim_id)
        except UnknownFixtureError:
            raise HTTPException(409, detail={"code": "original_claim_unavailable"}) from None
        photo = parent.photo
        if photo:
            original = VAULT_ROOT / (photo.attachment_id + intake.PHOTO_EXTENSIONS[photo.content_type])
            if not original.is_file():
                raise HTTPException(409, detail={"code": "original_photo_unavailable"})
        return _evaluate_upload(claim, replacement, None, None, parent=parent,
                                correction=(run_id, correction.expected_revision, correction.reason))

    try:
        result, new_id = await run_in_threadpool(rerun)
    except store.ReviewConflict:
        raise HTTPException(409, detail={"code": "review_conflict"}) from None
    _set_run_headers(response, new_id)
    return result


@app.get("/api/claims/{run_id}/attachments/{attachment_id}")
def download_attachment(run_id: str, attachment_id: str) -> FileResponse:
    if not re.fullmatch(r"att-[0-9a-f]{32}", attachment_id):
        raise HTTPException(404, detail={"code": "attachment_not_found"})
    saved = _get_run(run_id)
    if saved.document is not None and saved.document.attachment_id == attachment_id:
        content_type, extension, filename = "application/pdf", ".pdf", "estimate.pdf"
    elif saved.photo is not None and saved.photo.attachment_id == attachment_id:
        content_type = saved.photo.content_type
        extension = intake.PHOTO_EXTENSIONS[content_type]
        filename = None
    elif saved.audio is not None and saved.audio.attachment_id == attachment_id:
        content_type, extension, filename = "audio/wav", ".wav", None
    else:
        raise HTTPException(404, detail={"code": "attachment_not_found"})
    path = VAULT_ROOT / f"{attachment_id}{extension}"
    if not path.is_file():
        raise HTTPException(404, detail={"code": "attachment_not_found"})
    return FileResponse(
        path, media_type=content_type, filename=filename,
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
    )


def _read_vision(claim: UploadClaimRequest, vision_json: str | None) -> VisionResult | None:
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
    return result


@capture_calls()
def _evaluate_upload(
    claim: Claim,
    estimate_file: tuple[bytes, str | None] | None,
    photo_file: tuple[bytes, str | None] | None,
    vision: VisionResult | None,
    *, correction: tuple[str, int, str] | None = None, parent: SavedClaimResponse | None = None,
    audio_file: tuple[bytes, str | None] | None = None,
    reservation: store.IntakeReservation | None = None,
) -> tuple[UploadedClaimResponse, str]:
    # A corrected estimate reuses the already validated attachment. The vault
    # contains its sanitized display copy; its bytes can differ from the upload.
    photo = parent.photo if parent else None
    audio = parent.audio if parent else None
    document = None
    stored_paths: list[Path] = []
    model_stages: dict[str, str] = {}
    try:
        if photo_file is not None:
            content, content_type = photo_file
            photo, path = intake.store_photo(VAULT_ROOT, content, content_type, vision)
            stored_paths.append(path)

        statement = None
        if parent:
            statement = next((Evidence(**item.model_dump()) for item in parent.evidence_store.evidences
                              if item.evidence_id == "ev-audio-statement"), None)
        elif audio_file is not None:
            content, content_type = audio_file
            audio, path = intake.store_audio(VAULT_ROOT, content, content_type)
            stored_paths.append(path)
            transcript = transcribe(content)
            model_stages["voice_note"] = transcript.status
            recheck = recheck_arabic_statement(
                content, transcript, claim.incident_date, claim.declared_amount_cents, claim.incident_type,
            )
            statement = statement_evidence(
                transcript, audio.attachment_id, incident_date=claim.incident_date,
                declared_amount_cents=claim.declared_amount_cents, incident_type=claim.incident_type,
                arabic_recheck=recheck,
            )

        if parent:
            # Older API runs can have a validated vision sidecar without a stored photo.
            photo_evidence = next((Evidence(**item.model_dump()) for item in parent.evidence_store.evidences
                                   if item.evidence_id == "ev-supplied-vision"), None)
        elif vision is not None:
            photo_evidence = vision_evidence(vision, attachment_id=photo.attachment_id if photo else None)
        elif photo is not None:
            photo_evidence = Evidence(
                "ev-supplied-vision", "image", photo.attachment_id,
                "The submitted photo has no attached vision result.",
                {"evidence_kind": "observation", "status": "model_unavailable", "observed_damage_parts": []},
                0.0,
            )
        else:
            photo_evidence = None

        if estimate_file is None:
            evaluation = prepare_claim(DATA_ROOT, claim.claim_id, vision=photo_evidence, statement=statement)
        else:
            attachment_id, path = intake.store_pdf(VAULT_ROOT, *estimate_file)
            stored_paths.append(path)
            try:
                estimate = read_pdf_estimate(path, attachment_id=attachment_id, model_stages=model_stages)
                estimate = replace(estimate, content_sha256=sha256(estimate_file[0]).hexdigest())
                reason = None
            except DocumentError as exc:
                estimate = None
                reason = exc.code
            document = DocumentIntakeResponse(
                attachment_id=attachment_id, status="needs_review" if reason else "extracted", reason=reason,
            )
            evaluation = prepare_uploaded_claim(DATA_ROOT, claim, estimate, reason, photo_evidence, statement)
        result = UploadedClaimResponse.model_validate({
            **evaluation.result, "document": document, "photo": photo, "audio": audio,
        })
        if parent:
            original_facts = [item for item in parent.evidence_store.evidences if item.source_type != "pdf"]
            rerun_facts = [item for item in result.evidence_store.evidences if item.source_type != "pdf"]
            if rerun_facts != original_facts:
                raise HTTPException(409, detail={"code": "original_claim_changed"})
        return result, _verify_and_save(evaluation, result, model_stages, correction, reservation)
    except Exception:
        for path in stored_paths:
            path.unlink(missing_ok=True)
        raise
