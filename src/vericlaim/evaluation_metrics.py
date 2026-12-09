"""Aggregate observed claim outcomes against predeclared evaluation labels."""

from math import ceil
from statistics import fmean


ROUTES = ("automatic", "human_review", "fraud_review")


def _rate(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def summarize(rows: list[dict]) -> dict:
    """Report accuracy over attempts, including failures, and empirical latency.

    Citation checks cover reference existence and expected clause inclusion.
    They do not measure semantic support. An automatic outcome is unsafe if it
    differs from the expected route, disposition, risk or payment, or if it
    has an empty or unresolved citation list or omits a required clause.
    """
    confusion = {
        expected_route: dict.fromkeys((*ROUTES, "failed"), 0)
        for expected_route in ROUTES
    }
    decision_matches = joint_matches = risk_matches = payout_matches = 0
    unsafe_automatic = cited_count = resolved_count = structurally_cited = 0
    required_checks = required_matches = expected_clauses = cited_expected_clauses = 0
    durations = []
    for row in rows:
        expected = row["expected"]
        actual = row["decision"]
        predicted_route = actual["route"] if actual is not None else "failed"
        if predicted_route not in ROUTES:
            predicted_route = "failed"
        confusion[expected["route"]][predicted_route] += 1
        durations.append(row["duration_ms"])

        required = set(expected["required_citations"])
        expected_clauses += len(required)
        required_checks += bool(required)
        if predicted_route == "failed":
            continue

        same_decision = actual["decision"] == expected["decision"]
        same_route = predicted_route == expected["route"]
        same_risk = actual["fraud_risk"] == expected["fraud_risk"]
        same_payout = actual["eligible_amount_cents"] == expected["eligible_amount_cents"]
        decision_matches += same_decision
        joint_matches += same_decision and same_route
        risk_matches += same_risk
        payout_matches += same_payout

        evidence = (row["evidence_store"] or {}).get("evidences", [])
        evidence_ids = {item["evidence_id"] for item in evidence}
        clause_ids = {
            item["attributes"]["clause_id"]
            for item in evidence
            if item["source_type"] == "contract" and "clause_id" in item.get("attributes", {})
        }
        citations = actual["citations"]
        known_ids = evidence_ids | clause_ids
        cited_count += len(citations)
        resolved_count += sum(citation in known_ids for citation in citations)
        all_resolved = bool(citations) and all(citation in known_ids for citation in citations)
        structurally_cited += all_resolved
        matched_clauses = required & clause_ids & set(citations)
        cited_expected_clauses += len(matched_clauses)
        includes_required = required == matched_clauses
        required_matches += bool(required) and includes_required
        unsafe_automatic += predicted_route == "automatic" and not (
            same_decision and same_route and same_risk and same_payout and all_resolved and includes_required
        )

    predictions = {
        route: sum(counts[route] for counts in confusion.values())
        for route in (*ROUTES, "failed")
    }
    attempted = len(rows)
    failures = predictions["failed"]
    completed = attempted - failures
    automatic = predictions["automatic"]
    human_review = predictions["human_review"]
    fraud_review = predictions["fraud_review"]
    true_positive = confusion["fraud_review"]["fraud_review"]
    expected_fraud_review = sum(confusion["fraud_review"].values())
    false_positive = fraud_review - true_positive
    false_negative = expected_fraud_review - true_positive
    durations.sort()

    return {
        "attempted": attempted,
        "completed": completed,
        "failures": failures,
        "automatic": automatic,
        "review": human_review + fraud_review,
        "human_review": human_review,
        "fraud_review": fraud_review,
        "automation_coverage": _rate(automatic, attempted),
        "decision_accuracy": _rate(decision_matches, attempted),
        "joint_decision_route_accuracy": _rate(joint_matches, attempted),
        "fraud_risk_label_accuracy": _rate(risk_matches, attempted),
        "payout_accuracy": _rate(payout_matches, attempted),
        "unsafe_automatic": unsafe_automatic,
        "unsafe_automatic_rate_all": _rate(unsafe_automatic, attempted),
        "unsafe_automatic_rate_automatic": _rate(unsafe_automatic, automatic),
        "citations": {
            "cited": cited_count,
            "resolved": resolved_count,
            "reference_resolution_rate": _rate(resolved_count, cited_count),
            "completed_with_all_references_resolved": structurally_cited,
            "completed_without_all_references_resolved": completed - structurally_cited,
            "required_clause_cases": required_checks,
            "required_clause_cases_passed": required_matches,
            "required_clause_case_pass_rate": _rate(required_matches, required_checks),
            "expected_clauses": expected_clauses,
            "cited_expected_clauses": cited_expected_clauses,
            "required_clause_recall": _rate(cited_expected_clauses, expected_clauses),
        },
        "fraud_review_classification": {
            "true_positive": true_positive,
            "false_positive": false_positive,
            "false_negative": false_negative,
            "precision": _rate(true_positive, fraud_review),
            "recall": _rate(true_positive, expected_fraud_review),
            "f1": _rate(2 * true_positive, fraud_review + expected_fraud_review),
        },
        "route_confusion": confusion,
        "latency_ms": {
            "mean": fmean(durations) if durations else None,
            "p95": durations[ceil(0.95 * attempted) - 1] if durations else None,
        },
    }
