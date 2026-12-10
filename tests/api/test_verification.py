import json
import re
import shutil
import sqlite3
import subprocess
from hashlib import sha256

import httpx
import pytest
from pydantic import ValidationError

from src.vericlaim import api, pipeline, store, verification_runner, verifier
from src.vericlaim.contracts import FixtureClaimResponse
from src.vericlaim.verification_runner import VerifierUnavailable
from test_pdf_upload import ESTIMATE_LINES, native_pdf, upload_estimate


pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=api.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as test_client:
        yield test_client


async def saved_verified_run(client, response):
    assert response.status_code == 200, response.text
    result = response.json()
    run_id = response.headers["X-Run-Id"]
    assert response.headers["Location"] == f"/api/claims/{run_id}"
    assert "verification" not in result

    saved = (await client.get(response.headers["Location"])).raise_for_status().json()
    receipt = saved["verification"]
    assert saved["run_id"] == receipt["run_id"] == run_id
    assert receipt["status"] == "verified"
    assert receipt["isolation"] == "process"
    assert re.fullmatch(r"[a-f0-9]{64}", receipt["snapshot_sha256"])
    assert result["decision"] == saved["decision"]
    assert result["evidence_store"] == saved["evidence_store"]
    assert receipt["decision_sha256"] == verifier.canonical_digest(saved["decision"])
    return saved


@pytest.mark.parametrize(
    "fixture_id,route,payout",
    [
        ("CLM-SYN-001", "automatic", 155000),
        ("CLM-SYN-003", "fraud_review", None),
    ],
)
async def test_fixture_decision_is_verified_before_persistence(client, fixture_id, route, payout):
    response = await client.post("/api/claims", json={"fixture_id": fixture_id})
    saved = await saved_verified_run(client, response)

    assert saved["decision"]["route"] == route
    assert saved["decision"]["eligible_amount_cents"] == payout
    if fixture_id == "CLM-SYN-003":
        assert saved["decision"]["fraud_score"] == 0.60
        assert "C-04" in saved["decision"]["citations"]


async def test_native_pdf_decision_is_verified_before_persistence(client):
    response = await upload_estimate(client, native_pdf(ESTIMATE_LINES))
    saved = await saved_verified_run(client, response)

    assert saved["document"]["status"] == "extracted"
    assert saved["decision"]["profile"] == "native_pdf"
    assert saved["decision"]["eligible_amount_cents"] == 155000


async def assert_not_published(client, response, *, status, code):
    assert response.status_code == status, response.text
    assert response.json()["detail"]["code"] == code
    assert "X-Run-Id" not in response.headers
    assert (await client.get("/api/reviews")).raise_for_status().json() == {"reviews": []}
    with sqlite3.connect(api.DB_PATH) as connection:
        assert connection.execute("SELECT COUNT(*) FROM claim_runs").fetchone() == (0,)


@pytest.mark.parametrize(
    "tamper",
    ["invented_citation", "irrelevant_citation", "payout", "review_route", "explanation"],
)
async def test_tampered_proposal_is_never_published(client, monkeypatch, tamper):
    decide = pipeline.decide

    def altered_decision(snapshot):
        proposal = decide(snapshot)
        if tamper == "invented_citation":
            proposal["citations"] += ["ev-no-such-evidence"]
        elif tamper == "irrelevant_citation":
            proposal["citations"] += ["ev-clause-c-02", "C-02"]
        elif tamper == "payout":
            proposal["eligible_amount_cents"] += 10000
            proposal["eligible_amount_eur"] += 100
        elif tamper == "review_route":
            proposal["route"] = "automatic"
            proposal["needs_human_review"] = False
        else:
            proposal["explanation"] = "The unrelated claim was approved unconditionally."
        return proposal

    monkeypatch.setattr(pipeline, "decide", altered_decision)
    fixture_id = "CLM-SYN-003" if tamper == "review_route" else "CLM-SYN-001"
    response = await client.post("/api/claims", json={"fixture_id": fixture_id})
    await assert_not_published(client, response, status=500, code="verification_rejected")


async def test_unavailable_verifier_is_fail_closed(client, monkeypatch):
    def unavailable(*args, **kwargs):
        raise VerifierUnavailable("Verifier could not start")

    monkeypatch.setattr(api, "verify_decision", unavailable)
    response = await client.post("/api/claims", json={"fixture_id": "CLM-SYN-001"})

    await assert_not_published(client, response, status=503, code="verifier_unavailable")


async def test_receipt_from_a_different_run_cannot_publish(client, monkeypatch):
    def stale_receipt(command, *, input, **kwargs):
        receipt = verifier.verify_request(json.loads(input))
        receipt["run_id"] = "0" * 32
        return subprocess.CompletedProcess(command, 0, json.dumps(receipt).encode(), b"")

    monkeypatch.setattr(verification_runner.subprocess, "run", stale_receipt)
    response = await client.post("/api/claims", json={"fixture_id": "CLM-SYN-001"})

    await assert_not_published(client, response, status=503, code="verifier_unavailable")


async def test_verification_input_excludes_full_source_fields_and_binds_digest(client, monkeypatch):
    verify_decision = api.verify_decision
    requests = []

    def inspect_request(run_id, snapshot, contract_sha256, decision, *, mode):
        requests.append(verifier.make_request(run_id, snapshot, contract_sha256, decision))
        return verify_decision(run_id, snapshot, contract_sha256, decision, mode=mode)

    monkeypatch.setattr(api, "verify_decision", inspect_request)
    response = await client.post("/api/claims", json={"fixture_id": "CLM-SYN-001"})
    saved = await saved_verified_run(client, response)
    (request,) = requests
    serialized = json.dumps(request)

    assert request["snapshot_sha256"] == saved["verification"]["snapshot_sha256"]
    assert "explanation" not in request["proposal"]
    assert '"source_ref"' not in serialized
    assert "damage-left-side.svg" not in serialized
    assert "repair-estimate.txt" not in serialized
    assert "claims.json" not in serialized
    stale = {**request, "snapshot_sha256": "0" * 64}
    with pytest.raises(verifier.VerificationError):
        verifier.verify_request(stale)


async def test_legacy_run_without_receipt_remains_readable(client):
    original = pipeline.evaluate_claim(api.DATA_ROOT, "CLM-SYN-001")
    run_id = store.save_run(api.DB_PATH, original)

    response = await client.get(f"/api/claims/{run_id}")

    assert response.status_code == 200, response.text
    assert response.json()["decision"] == original["decision"]
    assert response.json().get("verification") is None


async def test_confirmed_same_loss_chronology_requires_fraud_review(client, monkeypatch, tmp_path):
    test_data = tmp_path / "synthetic-case"
    for folder in ("sample-claim", "synthetic-dataset"):
        shutil.copytree(api.DATA_ROOT / folder, test_data / folder)
    claims_path = test_data / "synthetic-dataset" / "claims.json"
    claims = json.loads(claims_path.read_text(encoding="utf-8"))
    claim = next(row for row in claims if row["claim_id"] == "CLM-SYN-001")
    claim["incident"]["date"] = "2026-11-25"
    pdf = native_pdf(ESTIMATE_LINES)
    claim["verified_same_loss_repair_sha256"] = sha256(pdf).hexdigest()
    claims_path.write_text(json.dumps(claims), encoding="utf-8")
    monkeypatch.setattr(api, "DATA_ROOT", test_data)

    linked = await saved_verified_run(client, await upload_estimate(client, pdf))
    assert linked["decision"]["route_reasons"] == ["c04_linked_chronology_conflict"]
    assert linked["decision"]["route"] == "fraud_review"
    assert linked["decision"]["fraud_score"] == 0.40
    assert {"C-04", "ev-repair-link"} <= set(linked["decision"]["citations"])

    provisional = await saved_verified_run(client, await upload_estimate(client, pdf + b"\n"))
    assert provisional["decision"]["route"] == "human_review"
    assert provisional["decision"]["route_reasons"] == ["ordinary_reconciliation_conflict"]
    assert provisional["decision"]["fraud_score"] == 0.32


async def test_snapshot_identity_and_lineage_are_validated(client, monkeypatch):
    prepared = pipeline.prepare_claim(api.DATA_ROOT, "CLM-SYN-001")
    decision_id = prepared.result["decision"]["snapshot_id"]
    request = verifier.make_request("a" * 32, prepared.snapshot, prepared.contract_sha256, prepared.result["decision"])
    assert request["snapshot"]["snapshot_id"] == decision_id
    request["snapshot"]["snapshot_id"] = "snap-" + "0" * 64
    request["snapshot_sha256"] = verifier.canonical_digest(request["snapshot"])
    with pytest.raises(verifier.VerificationError, match="decision_mismatch"):
        verifier.verify_request(request)

    evidences = prepared.result["evidence_store"]["evidences"]
    evidences[0]["attributes"]["derived_from"] = [evidences[1]["evidence_id"]]
    evidences[1]["attributes"]["derived_from"] = ["ev-other-snapshot"]
    with pytest.raises(ValidationError, match="this snapshot"):
        FixtureClaimResponse.model_validate(prepared.result)
    evidences[1]["attributes"]["derived_from"] = [evidences[0]["evidence_id"]]
    with pytest.raises(ValidationError, match="contains a cycle"):
        FixtureClaimResponse.model_validate(prepared.result)
    del evidences[1]["attributes"]["derived_from"]
    assert FixtureClaimResponse.model_validate(prepared.result)

    prepared.result["evidence_store"]["findings"][0]["status"] = "confirmed_agreement"
    monkeypatch.setattr(api, "prepare_claim", lambda *args: prepared)
    response = await client.post("/api/claims", json={"fixture_id": "CLM-SYN-001"})
    assert response.status_code == 500
    assert response.json()["detail"]["code"] == "verification_rejected"
