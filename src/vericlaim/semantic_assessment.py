"""Assess starter-policy applicability and cross-source scope on normalized facts."""

import os
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

from . import model_gateway
from .arbiter import Snapshot
from .model_proposal import APPROVED_CLAUSES, CLAUSE_INSTRUCTIONS, ClauseId
from .verifier import STARTER_CONTRACT_SHA256, make_request


EvidenceId = Annotated[str, StringConstraints(pattern=r"^ev-[a-z0-9-]{1,64}$")]
ScopeRelation = Literal["compatible", "unrelated", "uncertain", "insufficient"]
ConflictCode = Literal["pre_incident_estimate", "material_amount_gap"]

ASSESSMENT_INSTRUCTIONS = """Assess the approved policy and repair scope for this synthetic claim.
Return the applicable clause IDs and the relation between the repair estimate and the incident.
Use the incident type, policy dates and line, repair and image parts, amount and chronology.
Compatible requires a collision and at least one matching repair and image part with the same
side on an estimate that is not partial. Compatible scope alone does not establish that
the documents refer to the same loss. Cite ev-repair-scope and the matching image evidence ID.
A bodywork estimate for a mechanical failure is unrelated. Cite ev-form-incident and
ev-repair-scope. An absent estimate is insufficient; cite ev-form-incident. For a supplied
estimate without confirmed scope, return uncertain and cite ev-repair-scope.
Only report material conflicts with compatible scope. A repair date before the incident is
pre_incident_estimate. An estimate difference of both EUR 500 or more and 30 percent or more
of the declared amount is material_amount_gap. Use only the supplied IDs and facts."""


class AssessmentInput(model_gateway.GatewayContractPayload):
    facts: dict[str, JsonValue]
    approved_clauses: dict[ClauseId, str]


class SemanticAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    scope_relation: ScopeRelation
    scope_evidence_ids: Annotated[list[EvidenceId], Field(min_length=1, max_length=25)]
    applicable_clause_ids: Annotated[list[ClauseId], Field(max_length=5)]
    material_conflicts: Annotated[list[ConflictCode], Field(max_length=2)]


def assessment_enabled() -> bool:
    return os.environ.get("VERICLAIM_SEMANTIC_ASSESSMENT", "0") == "1"


def assess_claim(
    run_id: str, snapshot: Snapshot, contract_sha256: str, baseline: dict,
    approved_clauses: dict[str, str] | None = None,
) -> SemanticAssessment:
    if contract_sha256 != STARTER_CONTRACT_SHA256:
        raise model_gateway.ModelGatewayError("model_contract_unsupported")
    facts = make_request(run_id, snapshot, contract_sha256, baseline)["snapshot"]
    approved = approved_clauses or {clause_id: APPROVED_CLAUSES[clause_id] for clause_id in facts["clause_ids"]}
    assessment = model_gateway.complete_structured(
        "contract", AssessmentInput(facts=facts, approved_clauses=approved), SemanticAssessment,
        instructions=ASSESSMENT_INSTRUCTIONS + "\n" + CLAUSE_INSTRUCTIONS,
    )
    _validate_grounding(assessment, snapshot, facts, baseline)
    return assessment


def _validate_grounding(
    assessment: SemanticAssessment, snapshot: Snapshot, facts: dict, baseline: dict,
) -> None:
    expected_scope = {
        "provisional": "compatible",
        "unrelated": "unrelated",
        "unknown": "uncertain" if facts["repair"] is not None else "insufficient",
    }[snapshot.repair_link]
    image_ids = {image["evidence_id"] for image in facts["images"]}
    supported_scope_ids = {"ev-form-incident"} | image_ids
    required_scope_ids = {"ev-form-incident"}
    cites_match = True
    cited_scope_ids = set(assessment.scope_evidence_ids)
    if facts["repair"] is not None:
        supported_scope_ids.add("ev-repair-scope")
        required_scope_ids = {"ev-repair-scope"}
    if expected_scope == "compatible":
        related_images = image_ids.intersection(snapshot.repair_evidence_ids)
        supported_scope_ids -= image_ids - related_images
        cites_match = bool(cited_scope_ids.intersection(related_images))
    elif expected_scope == "unrelated":
        required_scope_ids.add("ev-form-incident")
        supported_scope_ids -= image_ids

    expected_clauses = {citation for citation in baseline["citations"] if citation in APPROVED_CLAUSES}
    expected_conflicts = {signal.code for signal in snapshot.signals}
    if (
        assessment.scope_relation != expected_scope
        or not required_scope_ids <= cited_scope_ids <= supported_scope_ids
        or not cites_match
        or len(cited_scope_ids) != len(assessment.scope_evidence_ids)
        or sorted(assessment.applicable_clause_ids) != sorted(expected_clauses)
        or sorted(assessment.material_conflicts) != sorted(expected_conflicts)
    ):
        raise model_gateway.ModelGatewayError("grounding_rejected")
