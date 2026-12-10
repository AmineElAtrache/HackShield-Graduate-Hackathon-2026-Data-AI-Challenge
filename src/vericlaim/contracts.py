"""HTTP contracts for the synthetic fixture API."""

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

from .semantic_assessment import SemanticAssessment
from .model_gateway import ModelCall
from .retrieval import RetrievalReport
from .retrieval import RetrievalReport
from .vision import Dimension, VisionId, VisionResult


class FixtureClaimRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fixture_id: Annotated[
        str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=128)
    ] = Field(examples=["CLM-SYN-001"])


class UploadClaimRequest(FixtureClaimRequest):
    vision_run_id: VisionId | None = None
    vision_attachment_id: VisionId | None = None


class HealthResponse(BaseModel):
    status: Literal["ok"]
    profile: Literal["fixture"]


class FixtureError(BaseModel):
    code: Literal["fixture_not_found"]
    message: str


class FixtureNotFoundResponse(BaseModel):
    detail: FixtureError


class EvidenceRecord(BaseModel):
    evidence_id: str
    source_type: Literal["form", "image", "pdf", "audio", "contract"]
    source_ref: str
    claim: str
    confidence: float
    attributes: dict[str, JsonValue]


class FraudSummary(BaseModel):
    score: float
    signals: list[str]


class ConsistencySummary(BaseModel):
    status: Literal["consistent", "ambiguous", "inconsistent"]
    issues: list[str]


class RepairFinding(BaseModel):
    kind: Literal["repair_packet_reconciliation"]
    status: Literal[
        "material_contradiction", "uncertain_relationship",
        "insufficient_evidence", "unrelated_evidence",
    ]
    attachment_relationship: Literal["provisional", "unknown", "unrelated"]
    evidence_ids: list[str]


class EvidenceStoreResponse(BaseModel):
    claim_id: str
    domain: Literal["auto"]
    evidences: list[EvidenceRecord]
    fraud: FraudSummary
    consistency: ConsistencySummary
    findings: list[RepairFinding]


class CoverageContext(BaseModel):
    date_in_force: bool | None
    collision_line: bool | None


class FraudSignalResponse(BaseModel):
    code: str
    weight: float
    activation: float
    reliability: float
    contribution: float
    evidence_ids: list[str]


CoverageOutcome = Literal["covered", "not_covered", "undetermined"]


class DecisionResponse(BaseModel):
    claim_id: str
    decision: CoverageOutcome
    coverage_assessment: CoverageOutcome
    coverage_context: CoverageContext
    route: Literal["automatic", "human_review", "fraud_review"]
    route_reasons: list[str]
    fraud_risk: Literal["low", "unknown", "high"]
    fraud_score: float
    fraud_signals: list[FraudSignalResponse]
    eligible_amount_cents: int | None
    eligible_amount_eur: float | None
    citations: list[str]
    confidence: float | None
    evidence_completeness: Literal["sufficient", "requires_review"]
    explanation: str
    needs_human_review: bool
    profile: Literal["fixture", "native_pdf", "ocr_pdf"]


class FixtureClaimResponse(BaseModel):
    decision: DecisionResponse
    evidence_store: EvidenceStoreResponse


class DocumentIntakeResponse(BaseModel):
    attachment_id: str
    status: Literal["extracted", "needs_review"]
    reason: str | None


class PhotoIntakeResponse(BaseModel):
    attachment_id: str
    content_type: Literal["image/jpeg", "image/png", "image/webp"]
    width: Dimension
    height: Dimension
    vision: VisionResult | None = None


class AudioIntakeResponse(BaseModel):
    attachment_id: str
    content_type: Literal["audio/wav"]
    sample_rate: Literal[16000, 24000]
    duration_ms: int


class UploadedClaimResponse(FixtureClaimResponse):
    document: DocumentIntakeResponse | None = None
    photo: PhotoIntakeResponse | None = None
    audio: AudioIntakeResponse | None = None


ReviewStatus = Literal["pending", "evidence_requested", "superseded"]


class EstimateCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: Annotated[int, Field(ge=0)]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class ReviewActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["request_more_evidence"]
    reason: Annotated[
        str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=1000)
    ]
    expected_revision: Annotated[int, Field(strict=True, ge=0)]


class ReviewEventResponse(BaseModel):
    event_id: str
    action: Literal["request_more_evidence", "replace_estimate", "check_voice_date"]
    actor: Literal["local_reviewer"]
    reason: str
    created_at: str
    previous_status: ReviewStatus
    new_status: ReviewStatus
    revision: int


class VoiceDateCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: Annotated[int, Field(strict=True, ge=0)]
    turn_id: Annotated[int, Field(strict=True, ge=0)]
    heard_date: date | None  # null records that the reviewer could not hear a date.


class ReviewStateResponse(BaseModel):
    status: ReviewStatus
    revision: int
    events: list[ReviewEventResponse]


class VerificationReceipt(BaseModel):
    status: Literal["verified"]
    run_id: str
    snapshot_sha256: str
    decision_sha256: str
    isolation: Literal["process", "container"]


class SavedClaimResponse(FixtureClaimResponse):
    run_id: str
    predecessor_run_id: str | None = None
    successor_run_id: str | None = None
    created_at: str
    document: DocumentIntakeResponse | None = None
    photo: PhotoIntakeResponse | None = None
    audio: AudioIntakeResponse | None = None
    review: ReviewStateResponse | None
    verification: VerificationReceipt | None = None
    model_stages: dict[str, str] | None = None
    model_calls: list[ModelCall] = Field(default_factory=list)
    proposal_rejection_reason: str | None = None
    semantic_assessment: SemanticAssessment | None = None
    retrieval: RetrievalReport | None = None


class ReviewQueueItem(BaseModel):
    run_id: str
    claim_id: str
    route: Literal["human_review", "fraud_review"]
    created_at: str
    status: ReviewStatus
    revision: int


class ReviewQueueResponse(BaseModel):
    reviews: list[ReviewQueueItem]


class DraftLetterResponse(BaseModel):
    draft: str
