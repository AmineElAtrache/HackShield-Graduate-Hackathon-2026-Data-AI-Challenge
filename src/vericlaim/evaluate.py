"""Measure the deterministic VeriClaim pipeline on the public organizer fixtures."""

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from .evaluation_metrics import summarize
from .pipeline import prepare_claim
from .verification_runner import VerifierUnavailable, verify_decision
from .verifier import VerificationError


def _expected_cases(data_root: Path) -> list[dict]:
    cases = json.loads(
        (data_root / "synthetic-dataset" / "expected-results.json").read_text(encoding="utf-8")
    )
    return [
        {
            "claim_id": case["claim_id"],
            "decision": case["coverage_decision"],
            "route": case["route"],
            "fraud_risk": case["fraud_risk"],
            "required_citations": case["required_citations"],
            "eligible_amount_cents": 155_000 if case["claim_id"] == "CLM-SYN-001" else None,
        }
        for case in cases
    ]


def _run_case(data_root: Path, expected: dict, mode: str) -> dict:
    started = perf_counter()
    row = {"expected": expected, "decision": None, "evidence_store": None, "error": None}
    try:
        prepared = prepare_claim(data_root, expected["claim_id"])
        row["verification"] = verify_decision(
            uuid4().hex, prepared.snapshot, prepared.contract_sha256,
            prepared.result["decision"], mode=mode,
        )
        row.update(prepared.result)
    except VerificationError as exc:
        row["error"] = exc.code
    except VerifierUnavailable:
        row["error"] = "verifier_unavailable"
    except (OSError, ValueError):
        row["error"] = "fixture_unreadable"
    row["duration_ms"] = round((perf_counter() - started) * 1000, 3)
    return row


def _perturb(data_root: Path, case_id: str, change: str, mode: str) -> dict:
    with TemporaryDirectory() as temporary:
        copy = Path(temporary)
        for directory in ("sample-claim", "synthetic-dataset"):
            shutil.copytree(data_root / directory, copy / directory)
        if change == "missing_estimate":
            (copy / "sample-claim" / "repair-estimate.txt").unlink()
        elif change == "corrupt_estimate":
            (copy / "sample-claim" / "repair-estimate.txt").write_bytes(b"\xff\xfeinvalid")
        else:
            path = copy / "synthetic-dataset" / "claims.json"
            claims = json.loads(path.read_text(encoding="utf-8"))
            claim = next(item for item in claims if item["claim_id"] == case_id)
            claim["estimated_amount_eur"] = 1_850
            path.write_text(json.dumps(claims), encoding="utf-8")
        expected = {
            "claim_id": case_id,
            "decision": "undetermined",
            "route": "human_review",
            "fraud_risk": "unknown",
            "required_citations": ["C-03"],
            "eligible_amount_cents": None,
        }
        return {"perturbation": change, **_run_case(copy, expected, mode)}


def evaluate(data_root: Path, mode: str) -> dict:
    cases = [_run_case(data_root, expected, mode) for expected in _expected_cases(data_root)]
    perturbations = [
        _perturb(data_root, "CLM-SYN-001", "missing_estimate", mode),
        _perturb(data_root, "CLM-SYN-001", "corrupt_estimate", mode),
        _perturb(data_root, "CLM-SYN-003", "amount_conflict_neutralized", mode),
    ]
    return {
        "profile": "public_fixtures_deterministic",
        "verification_mode": mode,
        "organizer_metrics": summarize(cases),
        "perturbation_metrics": summarize(perturbations),
        "organizer_cases": cases,
        "perturbations": perturbations,
    }


def _meets_expected_cases(rows: list[dict]) -> bool:
    for row in rows:
        actual, expected = row["decision"], row["expected"]
        if actual is None or any(
            actual[key] != expected[key]
            for key in ("claim_id", "decision", "route", "fraud_risk", "eligible_amount_cents")
        ):
            return False
        if not set(expected["required_citations"]) <= set(actual["citations"]):
            return False
    return True


def _write_json(path: Path, content: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--output", type=Path, default=Path("results/common.json"))
    parser.add_argument("--example-output", type=Path)
    parser.add_argument(
        "--verifier", choices=("process", "container"),
        default=os.environ.get("VERICLAIM_VERIFIER_MODE", "process"),
    )
    args = parser.parse_args()
    if args.example_output and args.example_output.resolve() == args.output.resolve():
        parser.error("--output and --example-output must be different paths")
    report = evaluate(args.data_root, args.verifier)
    _write_json(args.output, report)
    if args.example_output:
        example = next(
            row for row in report["organizer_cases"] if row["expected"]["claim_id"] == "CLM-SYN-001"
        )
        if _meets_expected_cases([example]):
            _write_json(args.example_output, example["decision"])
    print(f"Report written to {args.output}")
    rows = report["organizer_cases"] + report["perturbations"]
    return 0 if _meets_expected_cases(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
