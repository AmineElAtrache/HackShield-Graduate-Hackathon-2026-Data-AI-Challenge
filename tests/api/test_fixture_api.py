import json
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from jsonschema import Draft202012Validator

from src.vericlaim.api import app


ROOT = Path(__file__).resolve().parents[2]
EXPECTED_RESULTS = json.loads(
    (ROOT / "data/synthetic-dataset/expected-results.json").read_text(encoding="utf-8")
)
EVIDENCE_SCHEMA = json.loads(
    (ROOT / "contracts/evidence-store.schema.json").read_text(encoding="utf-8")
)


pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as test_client:
        yield test_client


async def test_health_reports_fixture_profile(client):
    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "profile": "fixture"}


@pytest.mark.parametrize(
    "expected", EXPECTED_RESULTS, ids=[case["claim_id"] for case in EXPECTED_RESULTS]
)
async def test_fixture_matches_cli_and_organizer_outcome(client, expected):
    fixture_id = expected["claim_id"]
    response = await client.post("/api/claims", json={"fixture_id": fixture_id})
    cli = subprocess.run(
        [sys.executable, "-B", "-m", "src.vericlaim", fixture_id],
        cwd=ROOT,
        check=True,
        capture_output=True,
        encoding="utf-8",
        timeout=20,
    )

    assert response.status_code == 200
    result = response.json()
    assert result == json.loads(cli.stdout)

    decision = result["decision"]
    evidence_store = result["evidence_store"]
    Draft202012Validator(EVIDENCE_SCHEMA).validate(evidence_store)
    assert decision["claim_id"] == evidence_store["claim_id"] == fixture_id
    assert decision["decision"] == expected["coverage_decision"]
    assert decision["route"] == expected["route"]
    assert decision["fraud_risk"] == expected["fraud_risk"]
    assert decision["profile"] == "fixture"

    evidences = evidence_store["evidences"]
    evidence_ids = {evidence["evidence_id"] for evidence in evidences}
    clause_ids = {
        evidence["attributes"]["clause_id"]
        for evidence in evidences
        if evidence["source_type"] == "contract" and "clause_id" in evidence["attributes"]
    }
    citations = set(decision["citations"])
    assert len(evidence_ids) == len(evidences)
    assert citations & evidence_ids
    assert set(expected["required_citations"]) <= citations <= evidence_ids | clause_ids


async def test_unknown_fixture_returns_404(client):
    response = await client.post("/api/claims", json={"fixture_id": "CLM-SYN-999"})

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "fixture_not_found"


async def test_bundled_sample_uses_original_inputs_without_assumed_policy_dates(client):
    claim_id = "CLM-DEMO-001"
    response = await client.post("/api/claims", json={"fixture_id": claim_id})
    cli = subprocess.run(
        [sys.executable, "-B", "-m", "src.vericlaim", claim_id],
        cwd=ROOT, check=True, capture_output=True, encoding="utf-8", timeout=20,
    )
    result = response.raise_for_status().json()
    assert json.loads(cli.stdout) == result
    assert result["decision"]["route_reasons"] == ["missing_policy"]
    assert result["decision"]["eligible_amount_cents"] is None
    evidences = result["evidence_store"]["evidences"]
    assert sum(entry["source_type"] == "image" for entry in evidences) == 3
    assert any(entry["source_ref"] == "claim.json#/incident/estimated_amount_eur" for entry in evidences)
    assert any(entry["source_ref"].startswith("repair-estimate.txt#") for entry in evidences)


@pytest.mark.parametrize(
    "body",
    [
        {},
        [],
        {"fixture_id": 1},
        {"fixture_id": None},
        {"fixture_id": "CLM-SYN-001", "data_root": "untrusted-fixtures"},
    ],
    ids=["missing-id", "not-an-object", "non-string", "null", "extra-field"],
)
async def test_invalid_fixture_request_returns_422(client, body):
    response = await client.post("/api/claims", json=body)

    assert response.status_code == 422


async def test_malformed_json_returns_422(client):
    response = await client.post(
        "/api/claims", content="{", headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 422
