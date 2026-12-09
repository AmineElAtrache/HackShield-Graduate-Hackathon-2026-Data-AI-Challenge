import json
import shutil
import tempfile
import unittest
from pathlib import Path

from src.vericlaim.pipeline import evaluate_claim


DATA_ROOT = Path(__file__).resolve().parents[1] / "data"


def copy_fixture_data(destination: Path) -> None:
    for folder in ("sample-claim", "synthetic-dataset"):
        shutil.copytree(DATA_ROOT / folder, destination / folder)


class FixturePipelineTests(unittest.TestCase):
    def test_organizer_outcomes_and_citations(self):
        expectations = json.loads(
            (DATA_ROOT / "synthetic-dataset" / "expected-results.json").read_text(
                encoding="utf-8"
            )
        )
        for expected in expectations:
            with self.subTest(claim_id=expected["claim_id"]):
                result = evaluate_claim(DATA_ROOT, expected["claim_id"])
                decision = result["decision"]
                store = result["evidence_store"]

                self.assertEqual(decision["claim_id"], expected["claim_id"])
                self.assertEqual(store["claim_id"], expected["claim_id"])
                self.assertEqual(decision["decision"], expected["coverage_decision"])
                self.assertEqual(decision["route"], expected["route"])
                self.assertEqual(decision["fraud_risk"], expected["fraud_risk"])
                self.assertEqual(
                    decision["needs_human_review"], expected["route"] != "automatic"
                )

                citations = set(decision["citations"])
                expected_clauses = set(expected["required_citations"])
                evidence_ids = {item["evidence_id"] for item in store["evidences"]}
                clause_ids = {
                    item.get("attributes", {}).get("clause_id")
                    for item in store["evidences"]
                    if item["source_type"] == "contract"
                }
                self.assertTrue(expected_clauses <= citations)
                self.assertTrue(expected_clauses <= clause_ids)
                self.assertTrue(citations & evidence_ids)
                self.assertEqual(citations - evidence_ids - clause_ids, set())

    def test_covered_claim_applies_the_deductible(self):
        decision = evaluate_claim(DATA_ROOT, "CLM-SYN-001")["decision"]

        self.assertEqual(decision["coverage_assessment"], "covered")
        self.assertEqual(decision["eligible_amount_eur"], 1550)

    def test_material_packet_conflict_triggers_fraud_review_below_threshold(self):
        decision = evaluate_claim(DATA_ROOT, "CLM-SYN-003")["decision"]

        self.assertAlmostEqual(decision["fraud_score"], 0.40 * 0.80 + 0.35 * 0.80)
        self.assertLess(decision["fraud_score"], 0.65)
        self.assertIn("c04_material_packet_conflict", decision["route_reasons"])
        self.assertEqual(decision["route"], "fraud_review")
        self.assertIsNone(decision["eligible_amount_eur"])

    def test_one_provisional_contradiction_requires_ordinary_review(self):
        for conflict, expected_score in (("amount", 0.35 * 0.80), ("date", 0.40 * 0.80)):
            with self.subTest(conflict=conflict), tempfile.TemporaryDirectory() as temp_dir:
                copied_data = Path(temp_dir) / "data"
                copy_fixture_data(copied_data)
                claim_path = copied_data / "synthetic-dataset" / "claims.json"
                claims = json.loads(claim_path.read_text(encoding="utf-8"))
                claim = next(item for item in claims if item["claim_id"] == "CLM-SYN-003")
                if conflict == "amount":
                    claim["incident"]["date"] = "2026-11-17"
                else:
                    claim["estimated_amount_eur"] = 1850
                claim_path.write_text(json.dumps(claims), encoding="utf-8")

                decision = evaluate_claim(copied_data, claim["claim_id"])["decision"]

                self.assertEqual(decision["route"], "human_review")
                self.assertEqual(decision["decision"], "undetermined")
                self.assertIn("ordinary_reconciliation_conflict", decision["route_reasons"])
                self.assertAlmostEqual(decision["fraud_score"], expected_score)
                self.assertIsNone(decision["eligible_amount_eur"])

    def test_packet_conflict_can_require_fraud_review_outside_coverage_period(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            copied_data = Path(temp_dir) / "data"
            copy_fixture_data(copied_data)
            policy_path = copied_data / "synthetic-dataset" / "policies.json"
            policies = json.loads(policy_path.read_text(encoding="utf-8"))
            policy = next(item for item in policies if item["policy_id"] == "POL-SYN-AUTO-003")
            policy["effective_to"] = "2026-11-24"
            policy_path.write_text(json.dumps(policies), encoding="utf-8")

            decision = evaluate_claim(copied_data, "CLM-SYN-003")["decision"]

        self.assertFalse(decision["coverage_context"]["date_in_force"])
        self.assertIn("c04_material_packet_conflict", decision["route_reasons"])
        self.assertEqual(decision["route"], "fraud_review")
        self.assertAlmostEqual(decision["fraud_score"], 0.60)

    def test_modified_contract_requires_review_before_payment(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            copied_data = Path(temp_dir) / "data"
            copy_fixture_data(copied_data)
            contract = copied_data / "synthetic-dataset" / "contracts" / "auto-policy-synthetic.md"
            original_text = contract.read_text(encoding="utf-8")
            contract.write_text(
                original_text.replace(
                    "the deductible stated in the policy is subtracted",
                    "twice the deductible stated in the policy is subtracted",
                ),
                encoding="utf-8",
            )

            decision = evaluate_claim(copied_data, "CLM-SYN-001")["decision"]

        self.assertEqual(decision["route"], "human_review")
        self.assertIn("unsupported_contract_version", decision["route_reasons"])
        self.assertIsNone(decision["eligible_amount_eur"])

    def test_unrelated_estimate_does_not_add_fraud_risk_to_exclusion(self):
        decision = evaluate_claim(DATA_ROOT, "CLM-SYN-004")["decision"]

        self.assertEqual(decision["coverage_assessment"], "not_covered")
        self.assertEqual(decision["fraud_score"], 0)
        self.assertEqual(decision["fraud_signals"], [])
        self.assertNotIn("c04_material_packet_conflict", decision["route_reasons"])

    def test_missing_estimate_keeps_other_evidence_and_routes_to_review(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            copied_data = Path(temp_dir) / "data"
            copy_fixture_data(copied_data)
            (copied_data / "sample-claim" / "repair-estimate.txt").unlink()

            result = evaluate_claim(copied_data, "CLM-SYN-001")

        decision = result["decision"]
        self.assertEqual(decision["decision"], "undetermined")
        self.assertEqual(decision["route"], "human_review")
        self.assertEqual(decision["fraud_risk"], "unknown")
        self.assertIsNone(decision["eligible_amount_eur"])
        self.assertIn("C-03", decision["citations"])
        retained_sources = {
            evidence["source_type"] for evidence in result["evidence_store"]["evidences"]
        }
        self.assertIn("form", retained_sources)

    def test_routing_and_scoring_do_not_depend_on_claim_id(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            copied_data = Path(temp_dir) / "data"
            copy_fixture_data(copied_data)
            claim_path = copied_data / "synthetic-dataset" / "claims.json"
            claims = json.loads(claim_path.read_text(encoding="utf-8"))
            renamed_ids = {}
            for index, claim in enumerate(claims, start=1):
                renamed_id = f"CLM-RENAMED-{index:03}"
                renamed_ids[claim["claim_id"]] = renamed_id
                claim["claim_id"] = renamed_id
            claim_path.write_text(json.dumps(claims), encoding="utf-8")

            for original_id, renamed_id in renamed_ids.items():
                with self.subTest(claim_id=original_id):
                    original = evaluate_claim(DATA_ROOT, original_id)["decision"]
                    renamed = evaluate_claim(copied_data, renamed_id)["decision"]
                    self.assertEqual(renamed["claim_id"], renamed_id)
                    for field in (
                        "decision",
                        "route",
                        "route_reasons",
                        "fraud_score",
                        "fraud_risk",
                        "eligible_amount_eur",
                    ):
                        self.assertEqual(renamed[field], original[field], field)


if __name__ == "__main__":
    unittest.main()
