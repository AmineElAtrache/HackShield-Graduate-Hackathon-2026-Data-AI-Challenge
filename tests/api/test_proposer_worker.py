import json
from pathlib import Path

import pytest

from src.vericlaim import proposer_worker
from src.vericlaim.model_proposal import APPROVED_CLAUSES
from src.vericlaim.pipeline import prepare_claim
from src.vericlaim.verifier import make_request


@pytest.mark.parametrize("change", ["extra_field", "wrong_contract", "altered_clause"])
def test_worker_rejects_unapproved_facts_before_inference(monkeypatch, change):
    case = prepare_claim(Path(__file__).resolve().parents[2] / "data", "CLM-SYN-001")
    snapshot = make_request("1" * 32, case.snapshot, case.contract_sha256, case.result["decision"])["snapshot"]
    clauses = APPROVED_CLAUSES.copy()
    if change == "extra_field":
        snapshot["policy"]["attachment_name"] = "private.pdf"
    elif change == "wrong_contract":
        snapshot["contract_sha256"] = "0" * 64
    else:
        clauses["C-01"] += " Extra text."
    monkeypatch.setattr(proposer_worker.model_gateway, "_request", lambda *a, **k: pytest.fail("unexpected inference"))
    with pytest.raises(ValueError):
        proposer_worker.propose(json.dumps({"snapshot": snapshot, "approved_clauses": clauses}).encode())


@pytest.mark.parametrize("media", [None, [], ["photo"]])
def test_relay_normalizes_empty_sdk_media_and_rejects_images(media):
    messages = [{"role": "system", "content": "instructions"}, {"role": "user", "content": "facts"}]
    request = {"model": "qwen3.5:4b", "messages": messages, "stream": False}
    if media is not None:
        messages[1]["images"] = media
    raw = json.dumps(request).encode()
    if media:
        with pytest.raises(ValueError):
            proposer_worker.chat_body(raw)
    else:
        forwarded = json.loads(proposer_worker.chat_body(raw))
        assert forwarded["messages"][1] == {"role": "user", "content": "facts"}
