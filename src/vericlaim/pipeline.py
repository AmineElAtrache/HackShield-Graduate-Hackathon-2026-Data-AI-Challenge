"""Extract and reconcile the organizer's synthetic fixture evidence."""

from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import asdict
from pathlib import Path
from typing import Literal

from .arbiter import Evidence, Signal, Snapshot, decide
from .fixtures import Claim, Estimate, load_claims, load_clauses, load_policies, read_estimate


# The first ruleset applies only to the original, normalized organizer clauses.
STARTER_CONTRACT_SHA256 = "a9ae8351ed128cb8e4e46a3fd28186e4277facc55db73bd5953c70aa7fe25729"
SVG_NS = "{http://www.w3.org/2000/svg}"
BODYWORK_PARTS = {"aile": "fender", "portiere": "door", "pare-chocs": "bumper"}
SIDES = {"gauche": "left", "droite": "right"}
AMOUNT_GAP_MIN_CENTS = 50_000
AMOUNT_GAP_MIN_PERCENT = 30
PACKET_RELIABILITY = 0.80


def _bodywork_parts(text: str) -> set[tuple[str, str]]:
    sections = re.split(r"\s+et\s+|[,;]", text.casefold().replace("portière", "portiere"))
    parts: set[tuple[str, str]] = set()
    for section in sections:
        for part, canonical in BODYWORK_PARTS.items():
            if re.search(rf"\b{part}\b", section):
                side = next((value for key, value in SIDES.items() if key in section), "")
                parts.add((canonical, side))
    return parts


def _visual_fixture(path: Path, index: int) -> Evidence:
    if path.stat().st_size > 256_000:
        raise ValueError("fixture illustration exceeds the size limit")
    root = ET.parse(path).getroot()
    title = root.findtext(f"{SVG_NS}title", default="")
    description = root.findtext(f"{SVG_NS}desc", default="")
    if root.tag != f"{SVG_NS}svg" or "syntheti" not in title.casefold() or not description:
        raise ValueError("unsupported fixture illustration")
    # The SVG annotations are authored metadata for the CPU fixture only.
    parts = _bodywork_parts(description) if "zone rouge" in description.casefold() else set()
    return Evidence(
        evidence_id=f"ev-fixture-image-{index}",
        source_type="image",
        source_ref=f"{path.name}#desc",
        claim=description,
        attributes={
            "evidence_kind": "observation",
            "profile": "fixture_annotation",
            "annotated_damage_parts": [list(part) for part in sorted(parts)],
        },
    )


def _repair_evidence(estimate: Estimate) -> tuple[Evidence, ...]:
    return (
        Evidence(
            "ev-repair-date", "pdf", f"{estimate.source_name}#L{estimate.date_line}",
            f"The submitted estimate is dated {estimate.date.isoformat()}.",
            {"evidence_kind": "observation", "issue_date": estimate.date.isoformat()},
        ),
        Evidence(
            "ev-repair-total", "pdf", f"{estimate.source_name}#L{estimate.total_line}",
            f"The explicit tax-included estimate total is EUR {estimate.total_cents / 100:.2f}.",
            {"evidence_kind": "observation", "amount_cents": estimate.total_cents},
        ),
        Evidence(
            "ev-repair-scope", "pdf", f"{estimate.source_name}#L{estimate.scope_line}",
            f"The estimate lists this repair scope: {estimate.scope}.",
            {"evidence_kind": "observation", "scope": estimate.scope},
        ),
    )


def _reconcile(
    claim: Claim, estimate: Estimate | None, images: list[Evidence], issues: list[str],
) -> tuple[Literal["provisional", "unrelated", "unknown"], tuple[str, ...], tuple[Signal, ...]]:
    if estimate is None:
        issues.append("missing_or_unsupported_estimate")
        return "unknown", (), ()

    repair_ids = ("ev-repair-date", "ev-repair-total", "ev-repair-scope")
    quote_parts = _bodywork_parts(estimate.scope)
    if claim.incident_type == "mechanical_failure" and quote_parts:
        issues.append("bodywork_estimate_outside_mechanical_scope")
        return "unrelated", repair_ids, ()

    related_images = [
        image.evidence_id for image in images
        if any(tuple(part) in quote_parts for part in image.attributes["annotated_damage_parts"])
    ]
    scope_tokens = set(re.findall(r"\w+", estimate.scope.casefold()))
    partial_scope = bool(scope_tokens & {"partial", "partiel", "partielle", "provisional", "acompte"})
    if claim.incident_type != "collision" or not related_images or partial_scope:
        issues.append("repair_scope_unconfirmed")
        return "unknown", repair_ids, ()

    scope_ids = ("ev-repair-scope", *related_images)
    signals: list[Signal] = []
    if estimate.date < claim.incident_date:
        signals.append(
            Signal(
                "pre_incident_estimate", 0.40, PACKET_RELIABILITY,
                ("ev-form-incident", "ev-repair-date", *scope_ids),
            )
        )
    gap = abs(claim.declared_amount_cents - estimate.total_cents)
    if (
        gap >= AMOUNT_GAP_MIN_CENTS
        and gap * 100 >= claim.declared_amount_cents * AMOUNT_GAP_MIN_PERCENT
    ):
        signals.append(
            Signal(
                "material_amount_gap", 0.35, PACKET_RELIABILITY,
                ("ev-form-amount", "ev-repair-total", *scope_ids),
            )
        )
    return "provisional", (*repair_ids, *related_images), tuple(signals)


def evaluate_claim(data_root: Path, claim_id: str) -> dict:
    claim = next((item for item in load_claims(data_root) if item.claim_id == claim_id), None)
    if claim is None:
        raise ValueError(f"unknown synthetic claim ID: {claim_id}")
    policy = load_policies(data_root).get(claim.policy_id)
    clauses = load_clauses(data_root)
    contract_sha256 = hashlib.sha256(json.dumps(clauses, sort_keys=True).encode()).hexdigest()
    evidences = [
        Evidence(
            "ev-form-incident", "form", "claims.json#/incident",
            "The claimant supplied the incident date, type and description.",
            {
                "evidence_kind": "declaration",
                "incident_date": claim.incident_date.isoformat(),
                "incident_type": claim.incident_type,
                "description": claim.description,
            },
        ),
        Evidence(
            "ev-form-amount", "form", "claims.json#/estimated_amount_eur",
            f"The claimant declared EUR {claim.declared_amount_cents / 100:.2f}.",
            {"evidence_kind": "declaration", "amount_cents": claim.declared_amount_cents},
        ),
    ]
    if policy:
        evidences.append(
            Evidence(
                "ev-policy-terms", "contract", "policies.json",
                "The policy record supplies dates, coverage and the deductible.",
                {
                    "evidence_kind": "observation",
                    "policy_id": policy.policy_id,
                    "effective_from": policy.effective_from.isoformat(),
                    "effective_to": policy.effective_to.isoformat(),
                    "date_in_force": policy.effective_from <= claim.incident_date <= policy.effective_to,
                    "collision_line": "collision_damage" in policy.coverage,
                    "deductible_cents": policy.deductible_cents,
                },
            )
        )
    evidences.extend(
        Evidence(
            f"ev-clause-{clause_id.lower()}", "contract", f"auto-policy-synthetic.md#{clause_id}",
            text, {"evidence_kind": "observation", "clause_id": clause_id},
        )
        for clause_id, text in clauses.items()
    )

    images = []
    issues = []
    for index, attachment in enumerate(claim.attachments):
        if attachment.suffix.lower() != ".svg":
            continue
        try:
            images.append(_visual_fixture(attachment, index))
        except (ET.ParseError, ValueError, OSError):
            issues.append("fixture_image_unreadable")
    evidences.extend(images)

    estimate = None
    text_estimates = [path for path in dict.fromkeys(claim.attachments) if path.suffix.lower() == ".txt"]
    if len(text_estimates) == 1:
        try:
            estimate = read_estimate(text_estimates[0])
        except (ValueError, OSError):
            issues.append("estimate_unreadable")
        else:
            evidences.extend(_repair_evidence(estimate))
    elif len(text_estimates) > 1:
        issues.append("ambiguous_estimate_selection")

    link, repair_ids, signals = _reconcile(claim, estimate, images, issues)
    snapshot = Snapshot(
        claim.claim_id, tuple(evidences), link, repair_ids, tuple(issues), signals,
        ruleset_supported=contract_sha256 == STARTER_CONTRACT_SHA256,
    )
    decision = decide(snapshot)
    reconciliation_status = {
        "provisional": "uncertain_relationship",
        "unknown": "insufficient_evidence",
        "unrelated": "unrelated_evidence",
    }[link]
    return {
        "decision": decision,
        "evidence_store": {
            "claim_id": claim.claim_id,
            "domain": "auto",
            "evidences": [asdict(entry) for entry in evidences],
            "fraud": {"score": snapshot.score, "signals": [signal.code for signal in signals]},
            "consistency": {
                "status": "inconsistent" if signals else "ambiguous" if issues else "consistent",
                "issues": [*snapshot.issues, *(signal.code for signal in signals)],
            },
            "findings": [{
                "kind": "repair_packet_reconciliation",
                "status": "material_contradiction" if signals else reconciliation_status,
                "attachment_relationship": link,
                "evidence_ids": ["ev-form-incident", *repair_ids],
            }],
        },
    }
