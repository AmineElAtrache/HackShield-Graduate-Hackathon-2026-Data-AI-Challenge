"""Evaluate the starter policy using structured evidence only."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


SourceType = Literal["form", "image", "pdf", "contract", "audio"]


@dataclass(frozen=True)
class Evidence:
    evidence_id: str
    source_type: SourceType
    source_ref: str
    claim: str
    attributes: dict
    confidence: float = 1.0


@dataclass(frozen=True)
class Signal:
    code: str
    weight: float
    reliability: float
    evidence_ids: tuple[str, ...]

    @property
    def contribution(self) -> float:
        return round(self.weight * self.reliability, 4)


@dataclass(frozen=True)
class Snapshot:
    claim_id: str
    evidences: tuple[Evidence, ...]
    repair_link: Literal["linked", "provisional", "unrelated", "unknown"]
    repair_evidence_ids: tuple[str, ...]
    issues: tuple[str, ...]
    signals: tuple[Signal, ...]
    ruleset_supported: bool
    profile: Literal["fixture", "native_pdf", "ocr_pdf"] = "fixture"
    # Claimant voice-note facts that contradict the form. They never change the fraud score.
    statement_conflicts: tuple[str, ...] = ()
    statement_date_unclear: bool = False
    snapshot_id: str | None = None

    @property
    def score(self) -> float:
        return round(min(1.0, sum((signal.contribution for signal in self.signals), 0.0)), 4)


FRAUD_THRESHOLD = 0.65


def decide(snapshot: Snapshot) -> dict:
    evidence = {entry.evidence_id: entry for entry in snapshot.evidences}
    if len(evidence) != len(snapshot.evidences):
        raise ValueError("duplicate evidence identifiers")

    terms = evidence.get("ev-policy-terms")
    incident = evidence["ev-form-incident"]
    event_type = incident.attributes["incident_type"]
    date_in_force = terms.attributes["date_in_force"] if terms else None
    collision_line = terms.attributes["collision_line"] if terms else None
    signal_codes = {signal.code for signal in snapshot.signals}

    route = "human_review"
    decision = "undetermined"
    coverage_assessment = "undetermined"
    risk = "unknown"
    payout_cents = None
    clause_ids: tuple[str, ...] = ()
    supporting_ids = ["ev-form-incident"]
    if terms:
        supporting_ids.append(terms.evidence_id)
    reason = "insufficient_repair_evidence"
    explanation = "A reviewer needs readable, applicable repair evidence for the claimed collision."
    if snapshot.repair_evidence_ids:
        supporting_ids.extend(snapshot.repair_evidence_ids)

    if not snapshot.ruleset_supported:
        reason = "unsupported_contract_version"
        explanation = "A reviewer must evaluate the supplied contract version."
    elif not terms:
        reason = "missing_policy"
        explanation = "A reviewer must verify the policy before determining coverage."
    elif event_type == "collision" and snapshot.repair_link == "linked" and "pre_incident_estimate" in signal_codes:
        route, risk = "fraud_review", "high"
        clause_ids = ("C-01", "C-04")
        reason = "c04_linked_chronology_conflict"
        explanation = "An estimate verified as belonging to this collision predates the reported incident."
    elif (
        event_type == "collision"
        and snapshot.repair_link == "provisional"
        and {"pre_incident_estimate", "material_amount_gap"} <= signal_codes
    ):
        route, risk = "fraud_review", "high"
        clause_ids = ("C-01", "C-04")
        reason = "c04_material_packet_conflict"
        explanation = (
            "The submitted collision repair packet contains a pre-incident estimate "
            "and a material amount discrepancy. Verify the relationship to the loss."
        )
    elif snapshot.score >= FRAUD_THRESHOLD:
        route, risk = "fraud_review", "high"
        clause_ids = ("C-04",)
        reason = "risk_index_threshold"
        explanation = "The supported fraud signals reach the review threshold."
    elif snapshot.statement_conflicts:
        clause_ids = ("C-03",)
        reason = "claimant_statement_conflict"
        supporting_ids.append("ev-audio-statement")
        explanation = "A reviewer must reconcile the claimant's voice note with the claim form before deciding."
    elif snapshot.statement_date_unclear:
        clause_ids = ("C-03",)
        reason = "claimant_statement_date_unclear"
        supporting_ids.append("ev-audio-statement")
        explanation = "A reviewer must listen to the voice note to check the incident date."
    elif event_type == "mechanical_failure":
        route, decision, coverage_assessment, risk = (
            "automatic", "not_covered", "not_covered", "low"
        )
        clause_ids = ("C-02",)
        reason = "mechanical_failure_excluded"
        supporting_ids = ["ev-form-incident", "ev-policy-terms"]
        explanation = "The declared mechanical failure falls under the collision exclusion."
    elif event_type != "collision":
        reason = "unsupported_incident_type"
        explanation = "The starter ruleset requires manual review of this incident type."
    elif not date_in_force or not collision_line:
        reason = "coverage_requires_review"
        clause_ids = ("C-01",)
        explanation = "The verified terms do not establish active collision coverage for this incident."
    elif snapshot.signals:
        reason = "ordinary_reconciliation_conflict"
        clause_ids = ("C-03",)
        explanation = "A reviewer must resolve a discrepancy in the submitted repair evidence."
    elif snapshot.repair_link not in {"linked", "provisional"}:
        clause_ids = ("C-03",)
    else:
        route, decision, coverage_assessment, risk = "automatic", "covered", "covered", "low"
        reason = "covered_collision"
        clause_ids = ("C-01", "C-05")
        amount = evidence["ev-repair-total"].attributes["amount_cents"]
        payout_cents = max(0, amount - terms.attributes["deductible_cents"])
        explanation = (
            f"The collision is covered. The eligible repair estimate less the deductible "
            f"yields EUR {payout_cents / 100:.2f}."
        )

    for signal in snapshot.signals:
        supporting_ids.extend(signal.evidence_ids)
    contract_ids = [f"ev-clause-{clause_id.lower()}" for clause_id in clause_ids]
    missing = set(supporting_ids + contract_ids) - evidence.keys()
    if missing:
        raise ValueError(f"unresolved evidence citations: {', '.join(sorted(missing))}")

    return {
        "claim_id": snapshot.claim_id,
        **({"snapshot_id": snapshot.snapshot_id} if snapshot.snapshot_id is not None else {}),
        "decision": decision,
        "coverage_assessment": coverage_assessment,
        "coverage_context": {"date_in_force": date_in_force, "collision_line": collision_line},
        "route": route,
        "route_reasons": [reason],
        "fraud_risk": risk,
        "fraud_score": snapshot.score,
        "fraud_signals": [
            {
                "code": signal.code,
                "weight": signal.weight,
                "activation": 1.0,
                "reliability": signal.reliability,
                "contribution": signal.contribution,
                "evidence_ids": list(signal.evidence_ids),
            }
            for signal in snapshot.signals
        ],
        "eligible_amount_cents": payout_cents,
        "eligible_amount_eur": payout_cents / 100 if payout_cents is not None else None,
        "citations": list(dict.fromkeys([*supporting_ids, *contract_ids, *clause_ids])),
        "confidence": None,
        "evidence_completeness": "sufficient" if route == "automatic" else "requires_review",
        "explanation": explanation,
        "needs_human_review": route != "automatic",
        "profile": snapshot.profile,
    }
