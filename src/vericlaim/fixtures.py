"""Read the organizer's synthetic claim pack and text estimates."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal


@dataclass(frozen=True)
class Claim:
    claim_id: str
    policy_id: str
    incident_date: date
    incident_type: str
    description: str
    declared_amount_cents: int
    attachments: tuple[Path, ...]
    incident_source: str = "claims.json#/incident"
    amount_source: str = "claims.json#/estimated_amount_eur"
    verified_repair_sha256: str | None = None


@dataclass(frozen=True)
class Policy:
    policy_id: str
    effective_from: date
    effective_to: date
    coverage: tuple[str, ...]
    deductible_cents: int


@dataclass(frozen=True)
class SourceSpan:
    """A half-open range in the extracted text of a one-based PDF page."""

    page_number: int
    start: int
    end: int
    method: Literal["native_pdf", "ocr_pdf"] = "native_pdf"


@dataclass(frozen=True)
class Estimate:
    date: date
    total_cents: int
    scope: str
    source_name: str
    date_line: int
    total_line: int
    scope_line: int
    date_span: SourceSpan | None = None
    total_span: SourceSpan | None = None
    scope_span: SourceSpan | None = None
    content_sha256: str | None = None


def load_sample_claim(data_root: Path) -> Claim:
    data_root = data_root.resolve()
    directory = data_root / "sample-claim"
    row = json.loads((directory / "claim.json").read_text(encoding="utf-8-sig"), parse_float=Decimal)
    incident = row["incident"]
    return Claim(
        claim_id=_text(row["claim_id"], "claim_id"),
        policy_id=_text(row["policy"]["policy_id"], "policy_id"),
        incident_date=_date(incident["date"], "incident.date"),
        incident_type="collision",
        description=_text(incident["description"], "incident.description"),
        declared_amount_cents=_cents(incident["estimated_amount_eur"], "incident.estimated_amount_eur"),
        attachments=tuple(_attachment(item["path"], directory, data_root) for item in row["attachments"]),
        incident_source="claim.json#/incident",
        amount_source="claim.json#/incident/estimated_amount_eur",
    )


class EstimateParseError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


CLAUSE_HEADING = re.compile(r"(?m)^## Clause (C-[0-9]+) - [^\n]+$")
EURO_TOTAL = re.compile(
    r"(?P<amount>(?:[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+|[0-9]+)"
    r"(?:[.,][0-9]{1,2})?)\s*EUR",
    re.IGNORECASE,
)


def _rows(path: Path) -> list[dict[str, Any]]:
    rows = json.loads(path.read_text(encoding="utf-8-sig"), parse_float=Decimal)
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError(f"{path.name} must contain an array of objects")
    return rows


def _text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must contain text")
    return value.strip()


def _date(value: object, field: str) -> date:
    value = _text(value, field)
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError(f"{field} must be an ISO date (YYYY-MM-DD)")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid calendar date") from exc


def _cents(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        raise ValueError(f"{field} must be a nonnegative EUR amount")
    amount = Decimal(value)
    if not amount.is_finite() or amount < 0:
        raise ValueError(f"{field} must be a nonnegative EUR amount in whole cents")
    numerator, denominator = amount.as_integer_ratio()
    cents, remainder = divmod(numerator * 100, denominator)
    if remainder:
        raise ValueError(f"{field} must be a nonnegative EUR amount in whole cents")
    return cents


def _attachment(value: object, source_dir: Path, data_root: Path) -> Path:
    relative_path = Path(_text(value, "attachment path"))
    path = (source_dir / relative_path).resolve()
    if relative_path.anchor or not path.is_relative_to(data_root):
        raise ValueError("fixture attachment must resolve inside the data directory")
    return path


def load_claims(data_root: Path) -> list[Claim]:
    data_root = data_root.resolve()
    source_dir = data_root / "synthetic-dataset"
    claims: list[Claim] = []
    seen_ids: set[str] = set()
    for row in _rows(source_dir / "claims.json"):
        claim_id = _text(row.get("claim_id"), "claim_id")
        if claim_id in seen_ids:
            raise ValueError(f"duplicate claim ID: {claim_id}")
        incident = row.get("incident")
        attachments = row.get("attachments")
        if not isinstance(incident, dict) or not isinstance(attachments, list):
            raise ValueError(f"{claim_id} requires an incident and an attachments array")
        verified_repair = row.get("verified_same_loss_repair_sha256")
        if verified_repair is not None and (
            not isinstance(verified_repair, str) or not re.fullmatch(r"[a-f0-9]{64}", verified_repair)
        ):
            raise ValueError(f"{claim_id} has an invalid verified repair digest")
        claims.append(
            Claim(
                claim_id=claim_id,
                policy_id=_text(row.get("policy_id"), "policy_id"),
                incident_date=_date(incident.get("date"), "incident.date"),
                incident_type=_text(incident.get("type"), "incident.type"),
                description=_text(incident.get("description"), "incident.description"),
                declared_amount_cents=_cents(row.get("estimated_amount_eur"), "estimated_amount_eur"),
                attachments=tuple(_attachment(path, source_dir, data_root) for path in attachments),
                verified_repair_sha256=verified_repair,
            )
        )
        seen_ids.add(claim_id)
    return claims


def load_policies(data_root: Path) -> dict[str, Policy]:
    policies: dict[str, Policy] = {}
    for row in _rows(data_root / "synthetic-dataset" / "policies.json"):
        policy_id = _text(row.get("policy_id"), "policy_id")
        if policy_id in policies:
            raise ValueError(f"duplicate policy ID: {policy_id}")
        effective_from = _date(row.get("effective_from"), "effective_from")
        effective_to = _date(row.get("effective_to"), "effective_to")
        coverage = row.get("coverage")
        if effective_from > effective_to or not isinstance(coverage, list):
            raise ValueError(f"{policy_id} requires a valid coverage period and a coverage array")
        policies[policy_id] = Policy(
            policy_id=policy_id,
            effective_from=effective_from,
            effective_to=effective_to,
            coverage=tuple(_text(item, "coverage item") for item in coverage),
            deductible_cents=_cents(row.get("deductible_eur"), "deductible_eur"),
        )
    return policies


def load_clauses(data_root: Path) -> dict[str, str]:
    path = data_root / "synthetic-dataset" / "contracts" / "auto-policy-synthetic.md"
    sections = CLAUSE_HEADING.split(path.read_text(encoding="utf-8-sig"))
    clauses: dict[str, str] = {}
    for clause_id, body in zip(sections[1::2], sections[2::2]):
        if clause_id in clauses:
            raise ValueError(f"duplicate clause ID: {clause_id}")
        clauses[clause_id] = _text(body, clause_id)
    if not clauses:
        raise ValueError("synthetic contract has no recognized clauses")
    return clauses


def read_estimate(path: Path) -> Estimate:
    content = path.read_bytes()
    estimate = parse_labeled_estimate([(None, content.decode("utf-8-sig"))], path.name)
    return replace(estimate, content_sha256=sha256(content).hexdigest())


def parse_labeled_estimate(
    pages: Iterable[tuple[int | None, str]], source_name: str, *,
    ocr_pages: frozenset[int] = frozenset(),
) -> Estimate:
    """Read the starter estimate's explicit date, gross EUR total and repair scope."""
    fields: dict[str, tuple[str, int, SourceSpan | None]] = {}
    labels = ("date du devis", "montant total ttc", "zone")
    for page_number, page_text in pages:
        offset = 0
        for line_number, line in enumerate(page_text.splitlines(keepends=True), 1):
            start = offset
            offset += len(line)
            label, separator, value = line.partition(":")
            label = " ".join(label.lower().split())
            if not separator or label not in labels:
                continue
            if label in fields:
                raise EstimateParseError("estimate_ambiguous", f"duplicate estimate field: {label}")
            value = value.strip()
            if not value:
                raise EstimateParseError("estimate_invalid_fields", f"{label} must contain text")
            span = (
                SourceSpan(
                    page_number, start, start + len(line.rstrip()),
                    "ocr_pdf" if page_number in ocr_pages else "native_pdf",
                )
                if page_number is not None else None
            )
            fields[label] = (value, line_number, span)

    missing = [label for label in labels if label not in fields]
    if missing:
        raise EstimateParseError("estimate_missing_fields", f"missing estimate fields: {', '.join(missing)}")
    date_text, date_line, date_span = fields["date du devis"]
    total_text, total_line, total_span = fields["montant total ttc"]
    scope, scope_line, scope_span = fields["zone"]
    total = EURO_TOTAL.fullmatch(total_text)
    if total is None:
        raise EstimateParseError("estimate_invalid_fields", "montant total ttc must be an explicit EUR amount")
    amount = re.sub(r"\s", "", total["amount"]).replace(",", ".")
    if len(amount.partition(".")[0]) > 12:
        raise EstimateParseError("estimate_invalid_fields", "montant total ttc exceeds the supported range")
    try:
        issued_on = _date(date_text, "date du devis")
        total_cents = _cents(Decimal(amount), "montant total ttc")
    except ValueError as exc:
        raise EstimateParseError("estimate_invalid_fields", str(exc)) from exc
    return Estimate(
        date=issued_on,
        total_cents=total_cents,
        scope=scope,
        source_name=source_name,
        date_line=date_line,
        total_line=total_line,
        scope_line=scope_line,
        date_span=date_span,
        total_span=total_span,
        scope_span=scope_span,
    )
