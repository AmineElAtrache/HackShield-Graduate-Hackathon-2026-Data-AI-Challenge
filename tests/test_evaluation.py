import unittest
from pathlib import Path
from unittest.mock import patch

from src.vericlaim.evaluate import _meets_expected_cases, evaluate
from src.vericlaim.evaluation_metrics import summarize
from src.vericlaim.verifier import make_request, verify_request


DATA_ROOT = Path(__file__).resolve().parents[1] / "data"


class EvaluationTests(unittest.TestCase):
    def test_public_cases_and_perturbations_are_reported_separately(self):
        def verify(run_id, snapshot, contract_digest, proposal, *, mode):
            self.assertEqual(mode, "process")
            return verify_request(make_request(run_id, snapshot, contract_digest, proposal))

        with patch("src.vericlaim.evaluate.verify_decision", side_effect=verify):
            report = evaluate(DATA_ROOT, "process")

        self.assertEqual(report["organizer_metrics"]["attempted"], 4)
        self.assertEqual(report["organizer_metrics"]["automatic"], 2)
        self.assertEqual(report["organizer_metrics"]["unsafe_automatic"], 0)
        self.assertEqual(report["perturbation_metrics"]["human_review"], 3)
        self.assertEqual(report["perturbation_metrics"]["attempted"], 3)
        self.assertTrue(_meets_expected_cases(report["organizer_cases"] + report["perturbations"]))

    def test_unsupported_automatic_payout_counts_as_unsafe(self):
        decision = {
            "claim_id": "CLM-SYN-001",
            "decision": "covered",
            "route": "automatic",
            "fraud_risk": "low",
            "eligible_amount_cents": 155_000,
        }
        row = {
            "expected": {**decision, "required_citations": ["C-01"]},
            "decision": {**decision, "eligible_amount_cents": 200_000, "citations": ["C-01", "ev-invented"]},
            "evidence_store": {
                "evidences": [{
                    "evidence_id": "ev-clause-c-01",
                    "source_type": "contract",
                    "attributes": {"clause_id": "C-01"},
                }],
            },
            "duration_ms": 10,
        }
        metrics = summarize([row])
        self.assertEqual(metrics["unsafe_automatic"], 1)
        self.assertEqual(metrics["payout_accuracy"], 0.0)
        self.assertEqual(metrics["citations"]["reference_resolution_rate"], 0.5)
        self.assertFalse(_meets_expected_cases([row]))
