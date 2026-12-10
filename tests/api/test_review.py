import asyncio
import re
from datetime import datetime

import httpx
import pytest

from src.vericlaim import api
from test_pdf_upload import ESTIMATE_LINES, native_pdf, upload_estimate


pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def isolated_storage(monkeypatch, tmp_path):
    database = tmp_path / "vericlaim.sqlite3"
    monkeypatch.setattr(api, "DB_PATH", database)
    monkeypatch.setattr(api, "VAULT_ROOT", tmp_path / "vault")
    return database


def new_client():
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api.app), base_url="http://testserver"
    )


async def create_fixture(client, fixture_id):
    response = await client.post("/api/claims", json={"fixture_id": fixture_id})
    assert response.status_code == 200, response.text
    run_id = response.headers["X-Run-Id"]
    assert response.headers["Location"] == f"/api/claims/{run_id}"
    return run_id, response.json()


def evidence_request(reason="Please submit a dated repair estimate."):
    return {"action": "request_more_evidence", "expected_revision": 0, "reason": reason}


async def test_corrected_estimate_creates_one_verified_successor(isolated_storage):
    async with new_client() as client:
        original = await upload_estimate(client, native_pdf(["unreadable estimate"]))
        parent = original.headers["X-Run-Id"]
        path = f"/api/reviews/{parent}"
        (await client.post(path + "/actions", json=evidence_request())).raise_for_status()

        async def submit():
            return await client.post(path + "/estimate", data={"expected_revision": "1", "reason": "Legible copy"},
                                     files={"estimate": ("new.pdf", native_pdf(ESTIMATE_LINES), "application/pdf")})

        attempts = await asyncio.gather(submit(), submit())
        assert sorted(r.status_code for r in attempts) == [200, 409]
        child = next(r.headers["X-Run-Id"] for r in attempts if r.is_success)
        previous = (await client.get(f"/api/claims/{parent}")).json()
        current = (await client.get(f"/api/claims/{child}")).json()
        assert previous["decision"] == original.json()["decision"]
        assert previous["successor_run_id"] == child and current["predecessor_run_id"] == parent
        assert previous["review"]["events"][-1]["reason"] == "Legible copy"
        assert previous["review"]["status"] == "superseded"
        assert current["verification"]["run_id"] == child
        assert current["decision"]["eligible_amount_cents"] == 155000
        assert (await client.get("/api/reviews")).json()["reviews"] == []


async def test_bundled_results_are_persisted_as_distinct_runs(isolated_storage):
    async with new_client() as client:
        first_id, first_result = await create_fixture(client, "CLM-SYN-001")
        second_id, second_result = await create_fixture(client, "CLM-SYN-001")

    assert first_id != second_id
    assert first_result == second_result
    assert isolated_storage.is_file()

    async with new_client() as client:
        saved = (await client.get(f"/api/claims/{first_id}")).raise_for_status().json()
        queue = (await client.get("/api/reviews")).raise_for_status().json()["reviews"]

    assert saved["run_id"] == first_id
    assert datetime.fromisoformat(saved["created_at"]).utcoffset() is not None
    assert saved["decision"] == first_result["decision"]
    assert saved["evidence_store"] == first_result["evidence_store"]
    assert saved["decision"]["eligible_amount_cents"] == 155_000
    assert saved["review"] is None
    assert queue == []


async def test_evidence_request_persists_original_result_and_audit(isolated_storage):
    async with new_client() as client:
        run_id, original = await create_fixture(client, "CLM-SYN-003")
        queued = (await client.get("/api/reviews")).raise_for_status().json()["reviews"]
        assert len(queued) == 1
        assert queued[0]["run_id"] == run_id
        assert queued[0]["claim_id"] == "CLM-SYN-003"
        assert queued[0]["route"] == "fraud_review"
        assert queued[0]["status"] == "pending"
        assert queued[0]["revision"] == 0

        case_url = f"/api/claims/{run_id}"
        review_url = f"/api/reviews/{run_id}/actions"
        response = await client.post(review_url, json=evidence_request())
        updated = response.raise_for_status().json()
        stale = await client.post(review_url, json=evidence_request())
        assert stale.status_code == 409, stale.text

    async with new_client() as client:
        saved = (await client.get(case_url)).raise_for_status().json()
        queued = (await client.get("/api/reviews")).raise_for_status().json()["reviews"]

    assert saved == updated
    assert saved["decision"] == original["decision"]
    assert saved["evidence_store"] == original["evidence_store"]
    assert saved["decision"]["fraud_score"] == 0.60
    assert saved["decision"]["eligible_amount_cents"] is None
    assert saved["review"]["status"] == "evidence_requested"
    assert saved["review"]["revision"] == 1
    (event,) = saved["review"]["events"]
    assert event["action"] == "request_more_evidence"
    assert event["actor"] == "local_reviewer"
    assert event["reason"] == evidence_request()["reason"]
    assert event["previous_status"] == "pending"
    assert event["new_status"] == "evidence_requested"
    assert event["revision"] == 1
    assert datetime.fromisoformat(event["created_at"]).utcoffset() is not None
    assert queued[0]["status"] == "evidence_requested"
    assert queued[0]["revision"] == 1


async def test_competing_review_requests_create_one_event(isolated_storage):
    async with new_client() as client:
        run_id, _ = await create_fixture(client, "CLM-SYN-002")
        url = f"/api/reviews/{run_id}/actions"
        responses = await asyncio.gather(
            client.post(url, json=evidence_request("Send the signed estimate.")),
            client.post(url, json=evidence_request("Send a photo of the damaged door.")),
        )
        saved = (await client.get(f"/api/claims/{run_id}")).raise_for_status().json()

    assert sorted(response.status_code for response in responses) == [200, 409]
    assert saved["review"]["revision"] == 1
    assert len(saved["review"]["events"]) == 1


async def test_missing_case_and_automatic_decision_cannot_be_reviewed(isolated_storage):
    missing_id = "0" * 32
    async with new_client() as client:
        automatic_id, _ = await create_fixture(client, "CLM-SYN-001")
        assert (await client.get(f"/api/claims/{missing_id}")).status_code == 404
        for target_id in (missing_id, automatic_id):
            response = await client.post(
                f"/api/reviews/{target_id}/actions", json=evidence_request()
            )
            assert response.status_code == 404, response.text


async def test_draft_letter_reflects_payout_or_fraud_review(isolated_storage):
    async with new_client() as client:
        approved_id, _ = await create_fixture(client, "CLM-SYN-001")
        fraud_id, _ = await create_fixture(client, "CLM-SYN-003")
        approval = (await client.get(f"/api/claims/{approved_id}/letter")).raise_for_status().json()
        fraud = (await client.get(f"/api/claims/{fraud_id}/letter")).raise_for_status().json()

    amount = r"(?<!\d)1[, .\u00a0\u202f]?550(?!\d)"
    assert "CLM-SYN-001" in approval["draft"]
    assert re.search(amount, approval["draft"])
    assert "CLM-SYN-003" in fraud["draft"]
    assert not re.search(amount, fraud["draft"])


async def test_uploaded_pdf_remains_attached_only_to_its_own_run(isolated_storage):
    content = native_pdf(ESTIMATE_LINES)
    async with new_client() as client:
        uploaded = (await upload_estimate(client, content)).raise_for_status()
        uploaded_id = uploaded.headers["X-Run-Id"]
        unrelated = (await upload_estimate(client, content)).raise_for_status()
        unrelated_id = unrelated.headers["X-Run-Id"]
        document = uploaded.json()["document"]
        attachment_id = document["attachment_id"]
        assert unrelated.json()["document"]["attachment_id"] != attachment_id

    async with new_client() as client:
        saved = (await client.get(f"/api/claims/{uploaded_id}")).raise_for_status().json()
        attachment = await client.get(f"/api/claims/{uploaded_id}/attachments/{attachment_id}")
        unowned = await client.get(f"/api/claims/{unrelated_id}/attachments/{attachment_id}")

    assert saved["document"] == document
    assert saved["evidence_store"] == uploaded.json()["evidence_store"]
    assert attachment.status_code == 200
    assert attachment.headers["content-type"] == "application/pdf"
    assert attachment.content == content
    assert unowned.status_code == 404
