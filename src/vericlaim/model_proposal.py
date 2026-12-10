"""Build evidence-only proposals for the deterministic verifier."""

from typing import Annotated, Literal
import os
from pathlib import Path
import subprocess

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

from . import model_gateway
from .arbiter import Snapshot
from .verifier import STARTER_CONTRACT_SHA256, make_request


ClauseId = Annotated[str, StringConstraints(pattern=r"^C-[0-9]{2}$")]
EvidenceId = Annotated[str, StringConstraints(pattern=r"^ev-[a-z0-9-]{1,64}$")]
EvidenceGroup = Literal["incident", "policy", "repair_packet", "declared_amount", "statement"]
GROUP_CITATIONS = {
    "incident": ("ev-form-incident",),
    "policy": ("ev-policy-terms",),
    "repair_packet": ("ev-repair-date", "ev-repair-total", "ev-repair-scope"),
    "declared_amount": ("ev-form-amount",),
    "statement": ("ev-audio-statement",),
}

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
fraud review. Either conflict alone requires human review. When fraud review does not apply
and statement_conflicts is not empty, the claimant's voice note contradicts the form: route to
human review with an undetermined decision and select the statement group. A mechanical-only
loss is excluded.
An unresolved statement_date_unclear requires human review under C-03 and the statement evidence group.
For automatic collision coverage, check the policy's collision line and date bounds, and deduct
the policy deductible from the verified total, with a zero minimum. eligible_amount_cents is
null for every outcome except covered with the automatic route; never use 0 to mean no payout.

Select evidence_groups: incident for the reported event, policy when supplied, repair_packet
when relying on an estimate, declared_amount only for a material amount contradiction,
statement for a voice-note contradiction or an unclear incident date.
For applicable repair scope copy each matching images[].evidence_id to image_evidence_ids.
For mechanical exclusion omit unrelated repair and image findings."""

CLAUSE_INSTRUCTIONS = """Choose the clauses that determine this outcome. For an accepted covered
collision select C-01 and C-05. For a mechanical exclusion select C-02 alone. For missing or
uncertain repair evidence, one ordinary reconciliation conflict, an unclear statement date or a voice-note contradiction
select C-03 alone. For the
two material packet contradictions select C-01 and C-04. For inactive collision coverage select
C-01 alone. An available clause is applicable only when its condition is met. Clauses other
than C-01 to C-05 are context only; never select them."""


class ProposalInput(model_gateway.GatewayEvidencePayload):
    snapshot: dict[str, JsonValue]
    approved_clauses: dict[ClauseId, str]


class DecisionProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    decision: Literal["covered", "not_covered", "undetermined"]
    route: Literal["automatic", "human_review", "fraud_review"]
    eligible_amount_cents: Annotated[int, Field(ge=0, le=10**15)] | None
    evidence_groups: Annotated[list[EvidenceGroup], Field(max_length=4)]
    image_evidence_ids: Annotated[list[EvidenceId], Field(max_length=25)]
    applicable_clause_ids: Annotated[list[ClauseId], Field(max_length=5)]


def propose_decision(
    run_id: str, snapshot: Snapshot, contract_sha256: str, baseline: dict,
    approved_clauses: dict[str, str] | None = None,
) -> dict:
    """Return a model candidate. Callers must independently verify it before use."""
    if contract_sha256 != STARTER_CONTRACT_SHA256:
        raise model_gateway.ModelGatewayError("model_contract_unsupported")
    projection = make_request(run_id, snapshot, contract_sha256, baseline)["snapshot"]
    approved = approved_clauses or {
        clause_id: APPROVED_CLAUSES[clause_id]
        for clause_id in projection["clause_ids"]
    }
    payload = ProposalInput(snapshot=projection, approved_clauses=approved)
    isolation = os.environ.get("VERICLAIM_PROPOSER_MODE", "process")
    if isolation == "container":
        mode = os.environ.get("VERICLAIM_MODEL_MODE")
        if mode == "hosted" and model_gateway.hosted_provider_name() == "meta":
            # Spend hosted budget and check permission on the host; the key stays with the relay.
            provider = model_gateway._hosted_provider()
        elif mode == "local" and model_gateway._local_provider().model == "ollama_chat/qwen3.5:4b":
            provider = model_gateway._local_provider()
        else:
            raise model_gateway.ModelGatewayError("proposer_profile_unsupported")
        result = _isolated_proposal(payload, run_id, provider)
    elif isolation == "process":
        result = model_gateway.complete_structured(
            "proposal", payload, DecisionProposal,
            instructions=PROPOSAL_INSTRUCTIONS + "\n" + CLAUSE_INSTRUCTIONS,
        )
    else:
        raise model_gateway.ModelGatewayError("model_config_invalid")
    available_images = {image["evidence_id"] for image in projection["images"]}
    if not set(result.image_evidence_ids) <= available_images:
        raise model_gateway.ModelGatewayError("proposal_image_mismatch")
    # Expand only the facts and clauses selected by the proposer. Duplicate or
    # inapplicable selections remain visible to the independent verifier.
    citations = [item for group in result.evidence_groups for item in GROUP_CITATIONS[group]]
    citations.extend(result.image_evidence_ids)
    citations.extend(f"ev-clause-{clause.lower()}" for clause in result.applicable_clause_ids)
    citations.extend(result.applicable_clause_ids)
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


def _isolated_proposal(
    payload: ProposalInput, run_id: str, provider: model_gateway.Provider,
) -> DecisionProposal:
    root = Path(__file__).resolve().parents[2]
    name = "vericlaim-proposal-" + run_id
    command = ["docker", "compose", "-f", str(root / "compose.proposer.yaml"), "run",
               "--no-deps", "--pull", "never", "--rm", "-T", "--name", name, "proposer"]
    environment = {
        key: value for key, value in os.environ.items()
        if key not in {"META_API_KEY", "OPENAI_API_KEY"}
    }
    environment["VERICLAIM_PROPOSER_PROVIDER"] = provider.name
    if provider.name == "meta":
        environment["VERICLAIM_META_MODEL"] = provider.model.removeprefix("meta/")
        environment["VERICLAIM_HOSTED_REASONING_EFFORT"] = provider.reasoning_effort or "high"
    try:
        run = subprocess.run(command, input=payload.model_dump_json().encode(), capture_output=True,
                             timeout=model_gateway.CALL_BUDGET_SECONDS + 15, cwd=root, env=environment)
    except subprocess.TimeoutExpired:
        try:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass
        raise model_gateway.ModelGatewayError("model_timeout") from None
    except OSError:
        raise model_gateway.ModelGatewayError("model_unavailable") from None
    for line in run.stderr.splitlines():
        prefix = b"VERICLAIM_CALL "
        if line.startswith(prefix) and len(line) <= 1024:
            try:
                attempt = model_gateway.ModelCall.model_validate_json(line.removeprefix(prefix))
            except ValueError:
                continue
            if (attempt.stage == "proposal" and attempt.isolation == "container"
                and attempt.provider == provider.name and attempt.model == provider.model):
                model_gateway.record_call(attempt)
                break
    if run.returncode or len(run.stdout) > model_gateway.MAX_RESPONSE_BYTES:
        raise model_gateway.ModelGatewayError("isolated_proposer_unavailable")
    try:
        return DecisionProposal.model_validate_json(run.stdout, strict=True)
    except ValueError:
        raise model_gateway.ModelGatewayError("model_invalid_response") from None
