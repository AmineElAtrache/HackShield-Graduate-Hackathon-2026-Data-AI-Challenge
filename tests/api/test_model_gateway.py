import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import BaseModel, ConfigDict

from src.vericlaim import model_gateway, model_proposal
from src.vericlaim.model_gateway import ModelGatewayError
from src.vericlaim.pipeline import prepare_claim
from src.vericlaim.semantic_documents import DocumentRequest, DocumentSpan, SemanticFields
from test_fixture_api import ROOT


class FakeResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    accepted: bool


class EvidenceProbe(model_gateway.GatewayEvidencePayload):
    claim_id: str


def sdk_result(payload, *, tool_calls=None):
    content = payload if isinstance(payload, str) else json.dumps(payload)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=tool_calls))]
    )


@pytest.fixture(autouse=True)
def gateway_environment(monkeypatch):
    for name in (
        "VERICLAIM_MODEL_MODE",
        "VERICLAIM_OLLAMA_MODEL",
        "VERICLAIM_OLLAMA_BASE_URL",
        "VERICLAIM_ALLOW_HOSTED",
        "VERICLAIM_HOSTED_MAX_CALLS",
        "OPENAI_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(model_gateway, "_hosted_calls", 0)


def allow_hosted(monkeypatch, budget="2"):
    monkeypatch.setenv("VERICLAIM_MODEL_MODE", "hosted")
    monkeypatch.setenv("VERICLAIM_ALLOW_HOSTED", "1")
    monkeypatch.setenv("VERICLAIM_HOSTED_MAX_CALLS", budget)
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-value")


def probe():
    return model_gateway.complete_structured(
        "proposal", EvidenceProbe(claim_id="CLM-SYN-001"), FakeResult,
        instructions="Return an acceptance result.",
    )


def test_disabled_gateway_keeps_fixture_mode_offline(monkeypatch):
    def unexpected(**options):
        pytest.fail(f"Disabled gateway attempted a model call with keys {sorted(options)}")

    monkeypatch.setattr(model_gateway, "_completion", unexpected)
    assert not model_gateway.model_enabled()
    with pytest.raises(ModelGatewayError, match="^model_disabled$"):
        probe()


@pytest.mark.parametrize("mode", ["local", "hosted"])
def test_real_proposer_builds_evidence_only_provider_request(monkeypatch, mode):
    if mode == "hosted":
        allow_hosted(monkeypatch)
    else:
        monkeypatch.setenv("VERICLAIM_MODEL_MODE", mode)
    evaluation = prepare_claim(ROOT / "data", "CLM-SYN-001")
    baseline = evaluation.result["decision"]
    calls = []

    def capture(**options):
        calls.append(options)
        return sdk_result({
            "decision": baseline["decision"],
            "route": baseline["route"],
            "eligible_amount_cents": baseline["eligible_amount_cents"],
            "evidence_groups": ["incident", "policy", "repair_packet"],
            "image_evidence_ids": [image["evidence_id"] for image in
                                   json.loads(options["messages"][1]["content"])["snapshot"]["images"]],
            "applicable_clause_ids": ["C-01", "C-05"],
        })

    monkeypatch.setattr(model_gateway, "_completion", capture)
    candidate = model_proposal.propose_decision(
        uuid4().hex, evaluation.snapshot, evaluation.contract_sha256, baseline,
    )
    assert candidate == baseline

    (request,) = calls
    assert request["api_base"] == (
        "https://api.openai.com/v1" if mode == "hosted" else "http://127.0.0.1:11434"
    )
    assert request["model"].startswith("openai/" if mode == "hosted" else "ollama_chat/")
    assert not {"tools", "tool_choice", "functions", "function_call"} & request.keys()
    assert request["num_retries"] == 0
    assert request["stream"] is False
    assert 0 < request["timeout"] <= model_gateway.CALL_BUDGET_SECONDS
    assert request["max_tokens"] == 1200
    schema = request["response_format"]["json_schema"]
    assert schema["strict"] is True
    assert schema["schema"] == model_proposal.DecisionProposal.model_json_schema()
    assert [message["role"] for message in request["messages"]] == ["system", "user"]
    sent = request["messages"][-1]["content"]
    data = json.loads(sent)
    assert set(data) == {"snapshot", "approved_clauses"}
    assert data["snapshot"]["repair"]["total_cents"] == 185000
    assert data["approved_clauses"]["C-05"] == model_proposal.APPROVED_CLAUSES["C-05"]
    for forbidden in (
        "source_ref", "client-estimate.pdf", "repair-estimate.txt", "claims.json",
        "explanation", "raw_document", "1850 EUR", "http://", "https://",
    ):
        assert forbidden not in sent


def test_document_stage_stays_local_in_hosted_profile(monkeypatch):
    allow_hosted(monkeypatch)
    calls = []

    def capture(**options):
        calls.append(options)
        return sdk_result({
            "fields": [{"role": "total", "span_id": "p1-l1", "value": "1850 EUR"}],
        })

    monkeypatch.setattr(model_gateway, "_completion", capture)
    document = DocumentRequest(
        spans=[DocumentSpan(span_id="p1-l1", page_number=1, text="Total including tax: 1850 EUR")]
    )
    result = model_gateway.complete_structured(
        "document", document, SemanticFields, instructions="Classify this line.",
    )
    assert result.fields[0].span_id == "p1-l1"
    (request,) = calls
    assert request["model"].startswith("ollama_chat/")
    assert request["api_base"] == "http://127.0.0.1:11434"
    assert request["api_key"] == "vericlaim-local"
    assert model_gateway._hosted_calls == 0


@pytest.mark.parametrize(
    "missing,code",
    [
        ("VERICLAIM_ALLOW_HOSTED", "hosted_not_authorized"),
        ("OPENAI_API_KEY", "hosted_not_authorized"),
        ("VERICLAIM_HOSTED_MAX_CALLS", "hosted_budget_required"),
    ],
)
def test_hosted_requires_explicit_permission_key_and_budget(monkeypatch, missing, code):
    allow_hosted(monkeypatch)
    monkeypatch.delenv(missing)
    monkeypatch.setattr(model_gateway, "_completion", lambda **_: pytest.fail("Unexpected request"))
    with pytest.raises(ModelGatewayError, match=f"^{code}$"):
        probe()


def test_hosted_timeout_falls_back_to_local_once_with_remaining_budget(monkeypatch):
    allow_hosted(monkeypatch)
    calls = []
    times = iter([100.0, 100.0, 118.0, 118.0, 118.0, 119.0])
    monkeypatch.setattr(model_gateway, "monotonic", lambda: next(times))

    def timeout_then_accept(**options):
        calls.append(options)
        if options["model"].startswith("openai/"):
            raise TimeoutError
        return sdk_result({"accepted": True})

    monkeypatch.setattr(model_gateway, "_completion", timeout_then_accept)
    with model_gateway.capture_calls() as attempts:
        assert probe().accepted is True
    assert model_gateway.current_calls() == []
    assert [(a.provider, a.status, a.duration_ms) for a in attempts] == [
        ("openai", "model_timeout", 18000), ("ollama", "ok", 1000),
    ]
    assert [a.estimated_provider_cost_usd for a in attempts] == [None, 0.0]
    hosted, local = calls
    assert hosted["timeout"] == model_gateway.HOSTED_TIMEOUT_SECONDS
    assert local["timeout"] == model_gateway.CALL_BUDGET_SECONDS - 18
    assert local["model"].startswith("ollama_chat/")
    assert local["messages"] == hosted["messages"]


def test_exhausted_hosted_budget_uses_only_local_for_next_call(monkeypatch):
    allow_hosted(monkeypatch, budget="1")
    calls = []

    def accept(**options):
        calls.append(options["model"])
        return sdk_result({"accepted": True})

    monkeypatch.setattr(model_gateway, "_completion", accept)
    assert probe().accepted and probe().accepted
    assert len(calls) == 2
    assert calls[0].startswith("openai/")
    assert calls[1].startswith("ollama_chat/")


@pytest.mark.parametrize(
    "result",
    [sdk_result("{bad"), sdk_result({"accepted": "true"}), sdk_result({"accepted": True}, tool_calls=["tool"])],
)
def test_invalid_hosted_responses_do_not_trigger_another_provider(monkeypatch, result):
    allow_hosted(monkeypatch)
    calls = []

    def invalid(**options):
        calls.append(options["model"])
        return result

    monkeypatch.setattr(model_gateway, "_completion", invalid)
    with pytest.raises(ModelGatewayError, match="^model_invalid_response$"):
        probe()
    assert len(calls) == 1 and calls[0].startswith("openai/")
