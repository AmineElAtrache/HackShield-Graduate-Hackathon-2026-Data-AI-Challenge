"""Recompute and verify a proposed decision from allowlisted facts only."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date

from .arbiter import Evidence, Signal, Snapshot, decide


STARTER_CONTRACT_SHA256 = "a9ae8351ed128cb8e4e46a3fd28186e4277facc55db73bd5953c70aa7fe25729"
AMOUNT_GAP_MIN_CENTS = 50_000
AMOUNT_GAP_MIN_PERCENT = 30
PACKET_RELIABILITY = 0.80
CLAUSE_IDS = frozenset({"C-01", "C-02", "C-03", "C-04", "C-05"})
REPAIR_IDS = ("ev-repair-date", "ev-repair-total", "ev-repair-scope")
BODYWORK_PARTS = {"aile": "fender", "portiere": "door", "pare-chocs": "bumper"}
SIDES = {"gauche": "left", "droite": "right"}
EVENT_TYPES = frozenset({"collision", "mechanical_failure", "unsupported"})
STATEMENT_CONFLICTS = ("statement_date_conflict", "statement_amount_conflict", "statement_event_conflict")


class VerificationError(ValueError):
    """Reject a verification request with a stable, data-free error code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def canonical_digest(value: object) -> str:
    encoded = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def bodywork_parts(text: str) -> set[tuple[str, str]]:
    sections = re.split(r"\s+et\s+|[,;]", text.casefold().replace("portière", "portiere"))
    parts: set[tuple[str, str]] = set()
    for section in sections:
        for part, canonical in BODYWORK_PARTS.items():
            if re.search(rf"\b{part}\b", section):
                side = next((value for key, value in SIDES.items() if key in section), "")
                parts.add((canonical, side))
    return parts


def is_partial_scope(text: str) -> bool:
    tokens = set(re.findall(r"\w+", text.casefold()))
    return bool(tokens & {"partial", "partiel", "partielle", "provisional", "acompte"})


def _object(value: object, *keys: str) -> dict:
    if type(value) is not dict or set(value) != set(keys):
        raise VerificationError("invalid_request")
    return value


def _token(value: object, pattern: str, code: str = "invalid_request") -> str:
    if not isinstance(value, str) or re.fullmatch(pattern, value) is None:
        raise VerificationError(code)
    return value


def _choice(value: object, *options: str) -> str:
    if not isinstance(value, str) or value not in options:
        raise VerificationError("invalid_request")
    return value


def _boolean(value: object) -> bool:
    if type(value) is not bool:
        raise VerificationError("invalid_request")
    return value


def _amount(value: object) -> int:
    if type(value) is not int or not 0 <= value <= 10**15:
        raise VerificationError("invalid_request")
    return value


def _date(value: object) -> date:
    try:
        return date.fromisoformat(_token(value, r"\d{4}-\d{2}-\d{2}"))
    except ValueError as exc:
        raise VerificationError("invalid_request") from exc


def _list(value: object, limit: int) -> list:
    if type(value) is not list or len(value) > limit:
        raise VerificationError("invalid_request")
    return value


def _parts(value: object) -> set[tuple[str, str]]:
    parts = set()
    for pair in _list(value, 9):
        if type(pair) is not list or len(pair) != 2:
            raise VerificationError("invalid_request")
        part, side = pair
        parts.add((_choice(part, "door", "fender", "bumper"), _choice(side, "left", "right", "")))
    return parts


def _image_parts(entry: Evidence) -> set[tuple[str, str]]:
    value = entry.attributes.get(
        "observed_damage_parts", entry.attributes.get("annotated_damage_parts", [])
    )
    return _parts(value)


def _project_snapshot(snapshot: Snapshot, contract_sha256: str) -> dict:
    entries = {entry.evidence_id: entry for entry in snapshot.evidences}
    if len(entries) != len(snapshot.evidences):
        raise VerificationError("invalid_snapshot")
    incident = entries["ev-form-incident"].attributes
    amount = entries["ev-form-amount"].attributes["amount_cents"]
    event_type = incident["incident_type"]
    terms = entries.get("ev-policy-terms")
    repair_scope = entries.get("ev-repair-scope")
    repair = None
    if repair_scope is not None:
        scope = repair_scope.attributes["scope"]
        repair = {
            "date": entries["ev-repair-date"].attributes["issue_date"],
            "total_cents": entries["ev-repair-total"].attributes["amount_cents"],
            "parts": [list(part) for part in sorted(bodywork_parts(scope))],
            "partial": is_partial_scope(scope),
        }
        linkage = entries.get("ev-repair-link")
        if linkage is not None:
            repair["linkage"] = {
                key: linkage.attributes[key] for key in ("registered_sha256", "observed_sha256")
            }
    return {
        "version": 1,
        "claim_id": snapshot.claim_id,
        "profile": snapshot.profile,
        "incident_type": event_type if event_type in EVENT_TYPES else "unsupported",
        "incident_date": incident["incident_date"],
        "declared_amount_cents": amount,
        "contract_sha256": contract_sha256,
        "clause_ids": sorted(
            clause for clause in CLAUSE_IDS
            if f"ev-clause-{clause.lower()}" in entries
        ),
        "policy": {
            key: terms.attributes[key]
            for key in ("effective_from", "effective_to", "collision_line", "deductible_cents")
        } if terms is not None else None,
        "repair": repair,
        "images": [
            {
                "evidence_id": entry.evidence_id,
                "parts": [list(part) for part in sorted(_image_parts(entry))],
            }
            for entry in snapshot.evidences if entry.source_type == "image"
        ],
        "statement_conflicts": sorted(snapshot.statement_conflicts),
        **({"statement_date_unclear": True} if snapshot.statement_date_unclear else {}),
        **({"snapshot_id": snapshot.snapshot_id} if snapshot.snapshot_id is not None else {}),
    }


def _validated_proposal(value: object) -> dict:
    proposal = _object(
        value, "claim_id", "decision", "route", "eligible_amount_cents", "citations", "decision_sha256",
    )
    _token(proposal["claim_id"], r"[A-Za-z0-9_-]{1,96}")
    _choice(proposal["decision"], "covered", "not_covered", "undetermined")
    _choice(proposal["route"], "automatic", "human_review", "fraud_review")
    if proposal["eligible_amount_cents"] is not None:
        _amount(proposal["eligible_amount_cents"])
    for citation in _list(proposal["citations"], 64):
        _token(citation, r"(?:ev-[a-z0-9-]{1,64}|C-\d{2})", "invalid_citations")
    _token(proposal["decision_sha256"], r"[a-f0-9]{64}")
    return proposal


def make_request(run_id: str, snapshot: Snapshot, contract_sha256: str, proposal: dict) -> dict:
    """Bind the exact proposal and omit its narrative and source data from the request."""
    try:
        projected = _project_snapshot(snapshot, contract_sha256)
        normalized_proposal = {
            key: proposal[key] for key in (
                "claim_id", "decision", "route", "eligible_amount_cents", "citations",
            )
        }
        normalized_proposal["decision_sha256"] = canonical_digest(proposal)
    except VerificationError:
        raise
    except (KeyError, TypeError, ValueError) as exc:
        raise VerificationError("invalid_snapshot") from exc
    _token(run_id, r"[a-f0-9]{32}")
    # Validate the allowlists before bytes are handed to any transport.
    _restore_snapshot(projected)
    _validated_proposal(normalized_proposal)
    return {
        "run_id": run_id,
        "snapshot": projected,
        "snapshot_sha256": canonical_digest(projected),
        "proposal": normalized_proposal,
    }


def _restore_snapshot(value: object) -> Snapshot:
    optional = tuple(
        name for name in ("statement_date_unclear", "snapshot_id") if isinstance(value, dict) and name in value
    )
    facts = _object(
        value, "version", "claim_id", "profile", "incident_type", "incident_date",
        "declared_amount_cents", "contract_sha256", "clause_ids", "policy", "repair", "images",
        "statement_conflicts", *optional,
    )
    if type(facts["version"]) is not int or facts["version"] != 1:
        raise VerificationError("invalid_request")
    claim_id = _token(facts["claim_id"], r"[A-Za-z0-9_-]{1,96}")
    profile = _choice(facts["profile"], "fixture", "native_pdf", "ocr_pdf")
    incident_type = _choice(facts["incident_type"], *EVENT_TYPES)
    incident_on = _date(facts["incident_date"])
    declared = _amount(facts["declared_amount_cents"])
    entries = [
        Evidence("ev-form-incident", "form", "", "", {"incident_type": incident_type}),
        Evidence("ev-form-amount", "form", "", "", {}),
    ]
    if facts["policy"] is not None:
        policy = _object(
            facts["policy"], "effective_from", "effective_to", "collision_line", "deductible_cents",
        )
        effective_from, effective_to = _date(policy["effective_from"]), _date(policy["effective_to"])
        if effective_to < effective_from:
            raise VerificationError("invalid_request")
        entries.append(Evidence("ev-policy-terms", "contract", "", "", {
            "date_in_force": effective_from <= incident_on <= effective_to,
            "collision_line": _boolean(policy["collision_line"]),
            "deductible_cents": _amount(policy["deductible_cents"]),
        }))
    supported = _token(facts["contract_sha256"], r"[a-f0-9]{64}") == STARTER_CONTRACT_SHA256
    clauses = [_choice(clause, *CLAUSE_IDS) for clause in _list(facts["clause_ids"], 5)]
    if len(clauses) != len(set(clauses)) or supported and set(clauses) != CLAUSE_IDS:
        raise VerificationError("invalid_snapshot")
    entries.extend(Evidence(f"ev-clause-{clause.lower()}", "contract", "", "", {}) for clause in clauses)
    conflicts = [_choice(code, *STATEMENT_CONFLICTS) for code in _list(facts["statement_conflicts"], 3)]
    if conflicts != sorted(set(conflicts)):
        raise VerificationError("invalid_snapshot")
    unclear = _boolean(facts.get("statement_date_unclear", False))
    snapshot_id = _token(facts["snapshot_id"], r"snap-[a-f0-9]{64}") if "snapshot_id" in facts else None
    if conflicts or unclear:
        entries.append(Evidence("ev-audio-statement", "audio", "", "", {}))

    images: dict[str, set[tuple[str, str]]] = {}
    for image in _list(facts["images"], 24):
        image = _object(image, "evidence_id", "parts")
        evidence_id = _token(image["evidence_id"], r"(?:ev-fixture-image-\d{1,5}|ev-supplied-vision)")
        if evidence_id in images:
            raise VerificationError("invalid_snapshot")
        images[evidence_id] = _parts(image["parts"])
        entries.append(Evidence(evidence_id, "image", "", "", {}))

    link = "unknown"
    repair_ids: tuple[str, ...] = ()
    signals: list[Signal] = []
    if facts["repair"] is not None:
        raw_repair = facts["repair"]
        linkage_key = ("linkage",) if isinstance(raw_repair, dict) and "linkage" in raw_repair else ()
        repair = _object(raw_repair, "date", "total_cents", "parts", "partial", *linkage_key)
        issued_on = _date(repair["date"])
        total = _amount(repair["total_cents"])
        quote_parts = _parts(repair["parts"])
        partial = _boolean(repair["partial"])
        compatible = tuple(evidence_id for evidence_id, parts in images.items() if parts & quote_parts)
        repair_ids = REPAIR_IDS
        entries.extend((
            Evidence("ev-repair-date", "pdf", "", "", {}),
            Evidence("ev-repair-total", "pdf", "", "", {"amount_cents": total}),
            Evidence("ev-repair-scope", "pdf", "", "", {}),
        ))
        if incident_type == "mechanical_failure" and quote_parts:
            link = "unrelated"
        elif incident_type == "collision" and compatible and not partial:
            link = "provisional"
            repair_ids += compatible
            scope_ids = ("ev-repair-scope", *compatible)
            reliability = PACKET_RELIABILITY
            if linkage_key:
                linkage = _object(repair["linkage"], "registered_sha256", "observed_sha256")
                registered = _token(linkage["registered_sha256"], r"[a-f0-9]{64}")
                observed = _token(linkage["observed_sha256"], r"[a-f0-9]{64}")
                if registered != observed:
                    raise VerificationError("invalid_snapshot")
                link, reliability = "linked", 1.0
                entries.append(Evidence("ev-repair-link", "pdf", "", "", {}))
                repair_ids += ("ev-repair-link",)
                scope_ids += ("ev-repair-link",)
            if issued_on < incident_on:
                signals.append(Signal(
                    "pre_incident_estimate", 0.40, reliability,
                    ("ev-form-incident", "ev-repair-date", *scope_ids),
                ))
            gap = abs(declared - total)
            if gap >= AMOUNT_GAP_MIN_CENTS and gap * 100 >= declared * AMOUNT_GAP_MIN_PERCENT:
                signals.append(Signal(
                    "material_amount_gap", 0.35, reliability,
                    ("ev-form-amount", "ev-repair-total", *scope_ids),
                ))
        if linkage_key and link != "linked":
            raise VerificationError("invalid_snapshot")
    return Snapshot(
        claim_id, tuple(entries), link, repair_ids, (), tuple(signals), supported, profile, tuple(conflicts), unclear,
        snapshot_id,
    )


def verify_request(request: dict) -> dict:
    """Issue a receipt only when the proposed decision matches the recomputed decision."""
    request = _object(request, "run_id", "snapshot", "snapshot_sha256", "proposal")
    run_id = _token(request["run_id"], r"[a-f0-9]{32}")
    snapshot = _restore_snapshot(request["snapshot"])
    snapshot_sha256 = _token(request["snapshot_sha256"], r"[a-f0-9]{64}")
    if canonical_digest(request["snapshot"]) != snapshot_sha256:
        raise VerificationError("stale_snapshot")
    proposal = _validated_proposal(request["proposal"])
    expected = decide(snapshot)
    proposed_citations = proposal["citations"]
    if (
        len(proposed_citations) != len(set(proposed_citations))
        or set(proposed_citations) != set(expected["citations"])
    ):
        raise VerificationError("invalid_citations")
    if proposal["eligible_amount_cents"] != expected["eligible_amount_cents"]:
        raise VerificationError("payout_mismatch")
    if any(proposal[key] != expected[key] for key in ("claim_id", "decision", "route")):
        raise VerificationError("decision_mismatch")
    decision_sha256 = canonical_digest(expected)
    if proposal["decision_sha256"] != decision_sha256:
        raise VerificationError("decision_mismatch")
    return {
        "status": "verified",
        "run_id": run_id,
        "snapshot_sha256": snapshot_sha256,
        "decision_sha256": decision_sha256,
    }
