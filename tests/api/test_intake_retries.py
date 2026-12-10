import asyncio
import json
import sqlite3
from threading import Event

import httpx
import pytest

from src.vericlaim import api
from src.vericlaim.verification_runner import VerifierUnavailable
from test_pdf_upload import ESTIMATE_LINES, native_pdf


pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=api.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


async def test_upload_replays_original_run_and_checks_payload(client):
    headers = {"Idempotency-Key": "estimate-retry"}
    form = {"claim_json": json.dumps({"fixture_id": "CLM-SYN-001"})}
    files = {"estimate": ("first.pdf", native_pdf(ESTIMATE_LINES), "application/pdf")}
    first = await client.post("/api/claims/upload", data=form, files=files, headers=headers)
    replay = await client.post("/api/claims/upload", data=form, files=files, headers=headers)

    assert first.status_code == replay.status_code == 200
    assert replay.headers["location"] == first.headers["location"]
    assert replay.json() == first.json()
    assert len(list(api.VAULT_ROOT.iterdir())) == 1
    files["estimate"] = ("first.pdf", files["estimate"][1] + b"\n", "application/pdf")
    conflict = await client.post("/api/claims/upload", data=form, files=files, headers=headers)
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "idempotency_key_reused"
    with sqlite3.connect(api.DB_PATH) as database:
        assert database.execute("SELECT COUNT(*) FROM claim_runs").fetchone() == (1,)


async def test_concurrent_retry_creates_one_verified_run(client, monkeypatch):
    started, release = Event(), Event()
    verify_decision = api.verify_decision

    def blocked_verifier(*args, **kwargs):
        started.set()
        assert release.wait(5)
        return verify_decision(*args, **kwargs)

    monkeypatch.setattr(api, "verify_decision", blocked_verifier)
    headers = {"Idempotency-Key": "concurrent"}
    payload = {"fixture_id": "CLM-SYN-003"}
    first = asyncio.create_task(client.post("/api/claims", json=payload, headers=headers))
    try:
        assert await asyncio.to_thread(started.wait, 5)
        active = await client.post("/api/claims", json=payload, headers=headers)
        assert active.status_code == 409
        assert active.headers["Retry-After"] == "1"
        assert active.json()["detail"]["code"] == "intake_in_progress"
    finally:
        release.set()
    saved = await first
    replay = await client.post("/api/claims", json=payload, headers=headers)
    assert saved.status_code == replay.status_code == 200
    assert saved.headers["X-Run-Id"] == replay.headers["X-Run-Id"]
    assert len((await client.get("/api/reviews")).json()["reviews"]) == 1


async def test_failed_attempt_can_retry_with_the_same_key(client, monkeypatch):
    def unavailable(*args, **kwargs):
        raise VerifierUnavailable("worker unavailable")

    headers = {"Idempotency-Key": "temporary-failure"}
    payload = {"fixture_id": "CLM-SYN-001"}
    with monkeypatch.context() as patch:
        patch.setattr(api, "verify_decision", unavailable)
        failed = await client.post("/api/claims", json=payload, headers=headers)
    retried = await client.post("/api/claims", json=payload, headers=headers)
    assert failed.status_code == 503
    assert retried.status_code == 200
