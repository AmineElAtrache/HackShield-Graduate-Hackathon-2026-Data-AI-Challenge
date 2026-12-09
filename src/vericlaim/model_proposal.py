"""Build evidence-only proposals for the deterministic verifier."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

from . import model_gateway
from .arbiter import Snapshot
from .verifier import STARTER_CONTRACT_SHA256, make_request


ClauseId = Annotated[str, StringConstraints(pattern=r"^C-[0-9]{2}$")]
Citation = Annotated[str, StringConstraints(pattern=r"^(ev-[a-z0-9-]{1,64}|C-[0-9]{2})$")]

# These are the approved clauses in STARTER_CONTRACT_SHA256. Keep the excerpts
# independent of the evidence store so even malformed inputs cannot replace them.
APPROVED_CLAUSES = {
    "C-01": (
        "Collision damage is covered when the incident occurs between the policy effective "
        "dates and the reported damage is consistent with the declared event."
    ),
    "C-02": "Mechanical failure without an insured collision is excluded from `collision_damage` coverage.",
    "C-03": (
        "The claimant must provide a description of the incident and reasonable evidence "
        "of the damage. Missing evidence does not prove fraud; it requires human review."
    ),
    "C-04": (
        "Material contradictions between the declared date, the damage description, the repair "
        "estimate and available history require a fraud review. A fraud signal is not, by itself, proof of fraud."
    ),
    "C-05": (
        "When a covered claim is accepted, the deductible stated in the policy is subtracted "
        "from the eligible repair amount."
    ),
}

PROPOSAL_INSTRUCTIONS = """Assess the supplied synthetic auto claim. Propose coverage, the review
route, eligible payout in integer EUR cents or null, cited evidence IDs, and applicable clause
IDs. Use only supplied facts and approved clauses. Missing material evidence requires human
review. A repair scope is provisionally applicable to a collision only when it is not partial
and an image shares a repair part and side. Within such a repair packet, a pre-incident estimate
and an amount gap of at least EUR 500 and at least 30% of the declared amount together require
fraud review. Either conflict alone requires human review. A mechanical-only loss is excluded.
For automatic collision coverage, check the policy's collision line and date bounds, and deduct
the policy deductible from the verified total, with a zero minimum.

Include ev-form-incident, and include ev-policy-terms when a policy is supplied. When citing a
repair packet, its fields are ev-repair-date, ev-repair-total, and ev-repair-scope. Cite matching
image evidence IDs when scope is applicable. Cite ev-form-amount for an amount contradiction.
Omit unrelated repair findings for a mechanical exclusion. Cite C-01 and C-05 for coverage,
C-02 for mechanical exclusion, C-03 for missing or uncertain repair evidence, and C-01 and C-04
for a material packet conflict. Each used C-XX policy clause needs its matching ev-clause-c-xx
evidence ID as well. Keep applicable_clause_ids equal to the cited policy clause IDs. Do not
invent source facts, IDs or clauses."""


class ProposalInput(model_gateway.GatewayEvidencePayload):
    snapshot: dict[str, JsonValue]
    approved_clauses: dict[ClauseId, str]


class DecisionProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    decision: Literal["covered", "not_covered", "undetermined"]
    route: Literal["automatic", "human_review", "fraud_review"]
    eligible_amount_cents: Annotated[int, Field(ge=0, le=10**15)] | None
    citations: Annotated[list[Citation], Field(max_length=64)]
    applicable_clause_ids: Annotated[list[ClauseId], Field(max_length=5)]


def propose_decision(
    run_id: str, snapshot: Snapshot, contract_sha256: str, baseline: dict,
) -> dict:
    """Return a model candidate. Callers must independently verify it before use."""
    if contract_sha256 != STARTER_CONTRACT_SHA256:
        raise model_gateway.ModelGatewayError("model_contract_unsupported")
    projection = make_request(run_id, snapshot, contract_sha256, baseline)["snapshot"]
    approved = {
        clause_id: APPROVED_CLAUSES[clause_id]
        for clause_id in projection["clause_ids"]
    }
    result = model_gateway.complete_structured(
        "proposal",
        ProposalInput(snapshot=projection, approved_clauses=approved),
        DecisionProposal,
        instructions=PROPOSAL_INSTRUCTIONS,
    )
    clause_ids = {citation for citation in result.citations if citation.startswith("C-")}
    if len(result.applicable_clause_ids) != len(clause_ids) or set(result.applicable_clause_ids) != clause_ids:
        raise model_gateway.ModelGatewayError("proposal_clause_mismatch")

    citations = result.citations
    # A valid model may return the same evidence in a different order. Preserve
    # unsupported and duplicate IDs so the verifier can detect them.
    expected_citations = baseline["citations"]
    if len(citations) == len(expected_citations) and set(citations) == set(expected_citations):
        citations = expected_citations
    return {
        **baseline,
        "decision": result.decision,
        "route": result.route,
        "eligible_amount_cents": result.eligible_amount_cents,
        "eligible_amount_eur": (
            result.eligible_amount_cents / 100 if result.eligible_amount_cents is not None else None
        ),
        "citations": citations,
    }
