"""Extract and reconcile the organizer's synthetic fixture evidence."""

from __future__ import annotations

import hashlib
import json
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Literal

from .arbiter import Evidence, Signal, Snapshot, decide
from .fixtures import Claim, Estimate, SourceSpan, load_claims, load_clauses, load_policies, load_sample_claim, read_estimate
from .verifier import (
    AMOUNT_GAP_MIN_CENTS,
    AMOUNT_GAP_MIN_PERCENT,
    PACKET_RELIABILITY,
    STARTER_CONTRACT_SHA256,
    bodywork_parts,
    canonical_digest,
    is_partial_scope,
)


SVG_NS = "{http://www.w3.org/2000/svg}"


class UnknownFixtureError(ValueError):
    """The requested ID is absent from the synthetic fixture pack."""


@dataclass(frozen=True)
class PreparedEvaluation:
    snapshot: Snapshot
    contract_sha256: str
    result: dict


def _visual_fixture(path: Path, index: int) -> Evidence:
    if path.stat().st_size > 256_000:
        raise ValueError("fixture illustration exceeds the size limit")
    root = ET.parse(path).getroot()
    title = root.findtext(f"{SVG_NS}title", default="")
    description = root.findtext(f"{SVG_NS}desc", default="")
    if root.tag != f"{SVG_NS}svg" or "syntheti" not in title.casefold() or not description:
        raise ValueError("unsupported fixture illustration")
    # The SVG annotations are authored metadata for the CPU fixture only.
    parts = bodywork_parts(description) if "zone rouge" in description.casefold() else set()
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


def _repair_field(
    estimate: Estimate, field: str, line: int, span: SourceSpan | None, text: str, value: dict,
) -> Evidence:
    locator = f"{estimate.source_name}#L{line}"
    attributes = {"evidence_kind": "observation", **value}
    if span is not None:
        locator = f"{estimate.source_name}#page={span.page_number}&line={line}"
        attributes["profile"] = span.method
        attributes["source_span"] = {
            "page_number": span.page_number,
            "start_offset": span.start,
            "end_offset": span.end,
        }
    return Evidence(f"ev-repair-{field}", "pdf", locator, text, attributes)


def _repair_evidence(estimate: Estimate) -> tuple[Evidence, ...]:
    return (
        _repair_field(
            estimate, "date", estimate.date_line, estimate.date_span,
            f"The submitted estimate is dated {estimate.date.isoformat()}.",
            {"issue_date": estimate.date.isoformat()},
        ),
        _repair_field(
            estimate, "total", estimate.total_line, estimate.total_span,
            f"The explicit tax-included estimate total is EUR {estimate.total_cents / 100:.2f}.",
            {"amount_cents": estimate.total_cents},
        ),
        _repair_field(
            estimate, "scope", estimate.scope_line, estimate.scope_span,
            f"The estimate lists this repair scope: {estimate.scope}.",
            {"scope": estimate.scope},
        ),
    )


def _reconcile(
    claim: Claim, estimate: Estimate | None, images: list[Evidence], issues: list[str],
) -> tuple[Literal["linked", "provisional", "unrelated", "unknown"], tuple[str, ...], tuple[Signal, ...]]:
    if estimate is None:
        issues.append("missing_or_unsupported_estimate")
        return "unknown", (), ()

    repair_ids = ("ev-repair-date", "ev-repair-total", "ev-repair-scope")
    quote_parts = bodywork_parts(estimate.scope)
    if claim.incident_type == "mechanical_failure" and quote_parts:
        issues.append("bodywork_estimate_outside_mechanical_scope")
        return "unrelated", repair_ids, ()

    related_images = [
        image.evidence_id for image in images
        if any(
            tuple(part) in quote_parts for part in image.attributes.get(
                "observed_damage_parts", image.attributes.get("annotated_damage_parts", [])
            )
        )
    ]
    if claim.incident_type != "collision" or not related_images or is_partial_scope(estimate.scope):
        issues.append("repair_scope_unconfirmed")
        return "unknown", repair_ids, ()

    linked = estimate.content_sha256 is not None and estimate.content_sha256 == claim.verified_repair_sha256
    linkage_ids = ("ev-repair-link",) if linked else ()
    reliability = 1.0 if linked else PACKET_RELIABILITY
    scope_ids = ("ev-repair-scope", *related_images, *linkage_ids)
    signals: list[Signal] = []
    if estimate.date < claim.incident_date:
        signals.append(
            Signal(
                "pre_incident_estimate", 0.40, reliability,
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
                "material_amount_gap", 0.35, reliability,
                ("ev-form-amount", "ev-repair-total", *scope_ids),
            )
        )
    return "linked" if linked else "provisional", (*repair_ids, *related_images, *linkage_ids), tuple(signals)


def get_fixture_claim(data_root: Path, claim_id: str) -> Claim:
    if claim_id == "CLM-DEMO-001" and (data_root / "sample-claim" / "claim.json").is_file():
        return load_sample_claim(data_root)
    claim = next((item for item in load_claims(data_root) if item.claim_id == claim_id), None)
    if claim is None:
        raise UnknownFixtureError(f"unknown synthetic claim ID: {claim_id}")
    return claim


def evaluate_claim(data_root: Path, claim_id: str) -> dict:
    return prepare_claim(data_root, claim_id).result


def prepare_claim(
    data_root: Path, claim_id: str, *, vision: Evidence | None = None, statement: Evidence | None = None,
) -> PreparedEvaluation:
    claim = get_fixture_claim(data_root, claim_id)
    return _evaluate(
        data_root, claim, _read_fixture_estimate(claim), profile="fixture", vision=vision, statement=statement,
    )


def prepare_uploaded_claim(
    data_root: Path, claim: Claim, estimate: Estimate | None, document_reason: str | None,
    vision: Evidence | None = None, statement: Evidence | None = None,
) -> PreparedEvaluation:
    profile = "native_pdf"
    if estimate is not None and any(
        span is not None and span.method == "ocr_pdf"
        for span in (estimate.date_span, estimate.scope_span, estimate.total_span)
    ):
        profile = "ocr_pdf"
    return _evaluate(
        data_root, claim, (estimate, document_reason), profile=profile, vision=vision, statement=statement,
    )


def _read_fixture_estimate(claim: Claim) -> tuple[Estimate | None, str | None]:
    candidates = [path for path in dict.fromkeys(claim.attachments) if path.suffix.lower() == ".txt"]
    if len(candidates) > 1:
        return None, "ambiguous_estimate_selection"
    if not candidates:
        return None, None
    try:
        return read_estimate(candidates[0]), None
    except (ValueError, OSError):
        return None, "estimate_unreadable"


def _evaluate(
    data_root: Path, claim: Claim, document: tuple[Estimate | None, str | None], *,
    profile: Literal["fixture", "native_pdf", "ocr_pdf"],
    vision: Evidence | None = None,
    statement: Evidence | None = None,
) -> PreparedEvaluation:
    estimate, document_reason = document
    policy = load_policies(data_root).get(claim.policy_id)
    clauses = load_clauses(data_root)
    contract_sha256 = hashlib.sha256(json.dumps(clauses, sort_keys=True).encode()).hexdigest()
    evidences = [
        Evidence(
            "ev-form-incident", "form", claim.incident_source,
            "The claimant supplied the incident date, type and description.",
            {
                "evidence_kind": "declaration",
                "incident_date": claim.incident_date.isoformat(),
                "incident_type": claim.incident_type,
                "description": claim.description,
            },
        ),
        Evidence(
            "ev-form-amount", "form", claim.amount_source,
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
    if vision is None:
        for index, attachment in enumerate(claim.attachments):
            if attachment.suffix.lower() != ".svg":
                continue
            try:
                images.append(_visual_fixture(attachment, index))
            except (ET.ParseError, ValueError, OSError):
                issues.append("fixture_image_unreadable")
    else:
        images.append(vision)
        status = vision.attributes["status"]
        if status != "ok":
            issues.append(f"vision_{status}")
        elif vision.attributes["disagreed_regions"]:
            issues.append("vision_damage_disagreement")
    evidences.extend(images)

    if estimate is not None:
        evidences.extend(_repair_evidence(estimate))
    if document_reason:
        issues.append(document_reason)
    conflicts: tuple[str, ...] = ()
    if statement is not None:
        evidences.append(statement)
        conflicts = tuple(statement.attributes["conflicts"])
        if statement.attributes["status"] != "transcribed":
            issues.append(f"statement_{statement.attributes['status']}")
        issues.extend(conflicts)
        issues.extend(statement.attributes.get("issues", []))
        if statement.attributes.get("unclear_date_turn_ids") or statement.attributes.get("requires_listening"):
            issues.append("statement_date_unclear")

    link, repair_ids, signals = _reconcile(claim, estimate, images, issues)
    if link == "linked":
        assert estimate is not None
        evidences.append(Evidence(
            "ev-repair-link", "pdf", estimate.source_name,
            "The repair estimate matches the independently registered estimate for this loss.",
            {
                "evidence_kind": "verified_relationship",
                "derived_from": ["ev-form-incident", "ev-repair-scope"],
                "registered_sha256": claim.verified_repair_sha256,
                "observed_sha256": estimate.content_sha256,
            },
        ))
    snapshot = Snapshot(
        claim.claim_id, tuple(evidences), link, repair_ids, tuple(issues), signals,
        ruleset_supported=contract_sha256 == STARTER_CONTRACT_SHA256,
        profile=profile,
        statement_conflicts=conflicts,
        statement_date_unclear="statement_date_unclear" in issues,
    )
    reconciliation_status = {
        "linked": "confirmed_agreement",
        "provisional": "uncertain_relationship",
        "unknown": "insufficient_evidence",
        "unrelated": "unrelated_evidence",
    }[link]
    evidence_store = {
        "claim_id": claim.claim_id,
        "domain": "auto",
        "evidences": [asdict(entry) for entry in evidences],
        "fraud": {"score": snapshot.score, "signals": [signal.code for signal in signals]},
        "consistency": {
            "status": "inconsistent" if signals else "ambiguous" if issues else "consistent",
            "issues": [*snapshot.issues, *(signal.code for signal in signals)],
        },
        "findings": [{
            "finding_id": "finding-repair-packet",
            "kind": "repair_packet_reconciliation",
            "status": "material_contradiction" if signals else reconciliation_status,
            "attachment_relationship": link,
            "evidence_ids": ["ev-form-incident", *repair_ids],
        }],
    }
    snapshot = replace(
        snapshot, snapshot_id=bind_snapshot(evidence_store, contract_sha256, profile),
    )
    result = {"decision": decide(snapshot), "evidence_store": evidence_store}
    return PreparedEvaluation(snapshot, contract_sha256, result)


def bind_snapshot(evidence_store: dict, contract_sha256: str, profile: str) -> str:
    return "snap-" + canonical_digest({
        "evidence_store": evidence_store, "contract_sha256": contract_sha256, "profile": profile,
    })
