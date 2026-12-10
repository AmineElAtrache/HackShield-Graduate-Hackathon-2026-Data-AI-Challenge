import json
from io import BytesIO

import pytest
from pypdf import PdfReader

from src.vericlaim import model_proposal, semantic_documents
from src.vericlaim.model_gateway import ModelGatewayError
from src.vericlaim.pipeline import evaluate_claim
from src.vericlaim.verifier import canonical_digest
from test_pdf_upload import anyio_backend, client, native_pdf, upload_estimate
from test_fixture_api import ROOT


pytestmark = pytest.mark.anyio

SEMANTIC_LINES = [
    "Estimate date: 2026-11-18",
    "Repair scope: portiere avant gauche",
    "Parts: 1000 EUR",
    "Labor: 500 EUR",
    "Subtotal: 1500 EUR",
    "Tax: 350 EUR",
    "Grand total incl. VAT: 1850 EUR",
]

FIELDS = {
    "fields": [
        {"role": "estimate_date", "span_id": "p1-l1", "value": "2026-11-18"},
        {"role": "repair_scope", "span_id": "p1-l2", "value": "portiere avant gauche"},
        {"role": "parts", "span_id": "p1-l3", "value": "1000 EUR"},
        {"role": "labor", "span_id": "p1-l4", "value": "500 EUR"},
        {"role": "subtotal", "span_id": "p1-l5", "value": "1500 EUR"},
        {"role": "tax", "span_id": "p1-l6", "value": "350 EUR"},
        {"role": "total", "span_id": "p1-l7", "value": "1850 EUR"},
    ],
}


@pytest.fixture
def proposal_calls(monkeypatch):
    monkeypatch.setenv("VERICLAIM_MODEL_MODE", "local")
    calls = []
    baseline = evaluate_claim(ROOT / "data", "CLM-SYN-001")["decision"]

    def fake(stage, payload, response_model, *, instructions):
        assert stage == "proposal"
        request = payload.model_dump(mode="json")
        calls.append(request)
        return response_model.model_validate({
            "decision": baseline["decision"],
            "route": baseline["route"],
            "eligible_amount_cents": baseline["eligible_amount_cents"],
            "evidence_groups": ["repair_packet", "policy", "incident"],
            "image_evidence_ids": [image["evidence_id"] for image in request["snapshot"]["images"]],
            "applicable_clause_ids": ["C-01", "C-05"],
        })

    monkeypatch.setattr(model_proposal.model_gateway, "complete_structured", fake)
    return calls


async def test_semantic_estimate_and_proposal_verified(client, monkeypatch, proposal_calls):
    def semantic(stage, payload, response_model, *, instructions):
        assert stage == "document"
        assert "untrusted document" in instructions
        assert [span.text for span in payload.spans] == SEMANTIC_LINES
        return response_model.model_validate(FIELDS)

    monkeypatch.setattr(semantic_documents, "complete_structured", semantic)
    pdf = native_pdf(SEMANTIC_LINES)
    response = await upload_estimate(client, pdf)
    assert response.status_code == 200, response.text
    saved = (await client.get(response.headers["Location"])).raise_for_status().json()
    assert saved["model_stages"] == {"document": "validated", "proposal": "verified"}
    assert saved["decision"]["eligible_amount_cents"] == 155000
    assert saved["verification"]["decision_sha256"] == canonical_digest(saved["decision"])
    total = next(e for e in saved["evidence_store"]["evidences"] if e["evidence_id"] == "ev-repair-total")
    span = total["attributes"]["source_span"]
    source = PdfReader(BytesIO(pdf)).pages[0].extract_text()
    assert source[span["start_offset"]:span["end_offset"]] == SEMANTIC_LINES[-1]
    assert len(proposal_calls) == 1
    proposal = proposal_calls[0]
    assert set(proposal) == {"snapshot", "approved_clauses"}
    payload = json.dumps(proposal)
    assert all(key not in payload for key in ("source_ref", "client-estimate.pdf", "1850 EUR", "explanation"))


@pytest.mark.parametrize("fault", ["wrong_span", "wrong_value", "duplicate_total", "timeout"])
async def test_unresolved_semantic_pdf_retains_review(client, monkeypatch, proposal_calls, fault):
    lines = list(SEMANTIC_LINES)
    if fault == "duplicate_total":
        lines.append("Total including tax: 5000 EUR")

    def semantic(stage, payload, response_model, *, instructions):
        assert fault != "duplicate_total"
        if fault == "timeout":
            raise ModelGatewayError("model_timeout")
        fields = [dict(field) for field in FIELDS["fields"]]
        if fault == "wrong_span":
            fields[-1]["span_id"] = "p1-l5"
        else:
            fields[-1]["value"] = "2500 EUR"
        return response_model.model_validate({"fields": fields})

    monkeypatch.setattr(semantic_documents, "complete_structured", semantic)
    response = await upload_estimate(client, native_pdf(lines))
    assert response.status_code == 200, response.text
    saved = (await client.get(response.headers["Location"])).raise_for_status().json()
    assert saved["model_stages"]["document"] != "validated"
    assert saved["model_stages"]["proposal"] == "verification_rejected"
    assert saved["decision"]["route"] == "human_review"
    assert saved["decision"]["eligible_amount_cents"] is None


@pytest.mark.parametrize("fault", ["invented_citation", "wrong_payout", "malformed", "unavailable"])
async def test_rejected_model_proposal_uses_verified_baseline(client, monkeypatch, proposal_calls, fault):
    transport = model_proposal.model_gateway.complete_structured

    def faulty(stage, payload, response_model, *, instructions):
        if fault in {"malformed", "unavailable"}:
            raise ModelGatewayError(f"model_{fault}")
        proposal = transport(stage, payload, response_model, instructions=instructions)
        if fault == "invented_citation":
            proposal.image_evidence_ids.append("ev-does-not-exist")
        else:
            proposal.eligible_amount_cents += 10000
        return proposal

    monkeypatch.setattr(model_proposal.model_gateway, "complete_structured", faulty)
    response = await client.post("/api/claims", json={"fixture_id": "CLM-SYN-001"})
    assert response.status_code == 200, response.text
    saved = (await client.get(response.headers["Location"])).raise_for_status().json()
    assert saved["decision"]["eligible_amount_cents"] == 155000
    assert "ev-does-not-exist" not in saved["decision"]["citations"]
    assert saved["model_stages"]["proposal"] != "verified"
    assert saved["verification"]["decision_sha256"] == canonical_digest(saved["decision"])
    if fault == "wrong_payout":
        assert saved["proposal_rejection_reason"]


@pytest.mark.parametrize("fault", [None, "foreign_evidence", "wrong_clause", "unrelated_scope", "model_timeout"])
async def test_scope_and_contract_assessment_is_grounded(client, monkeypatch, proposal_calls, fault):
    monkeypatch.setenv("VERICLAIM_SEMANTIC_ASSESSMENT", "1")
    proposal = model_proposal.model_gateway.complete_structured

    def complete(stage, payload, response_model, *, instructions):
        if stage == "proposal":
            return proposal(stage, payload, response_model, instructions=instructions)
        assert stage == "contract"
        assert set(payload.approved_clauses) == {"C-01", "C-02", "C-03", "C-04", "C-05"}
        serialized = payload.model_dump_json()
        assert all(key not in serialized for key in ('"source_ref":', '"description":', '"source_span":', ".svg"))
        scope_ids = ["ev-repair-scope", payload.facts["images"][0]["evidence_id"]]
        if fault == "foreign_evidence":
            scope_ids.append("ev-does-not-exist")
        elif fault == "model_timeout":
            raise ModelGatewayError(fault)
        return response_model.model_validate({
            "scope_relation": "unrelated" if fault == "unrelated_scope" else "compatible",
            "scope_evidence_ids": scope_ids,
            "applicable_clause_ids": ["C-02"] if fault == "wrong_clause" else ["C-01", "C-05"],
            "material_conflicts": [],
        })

    monkeypatch.setattr(model_proposal.model_gateway, "complete_structured", complete)
    response = await client.post("/api/claims", json={"fixture_id": "CLM-SYN-001"})
    assert response.status_code == 200, response.text
    saved = (await client.get(response.headers["Location"])).raise_for_status().json()
    assert saved["decision"]["eligible_amount_cents"] == 155000
    assert saved["verification"]["decision_sha256"] == canonical_digest(saved["decision"])
    assert saved["model_stages"]["proposal"] == "verified"
    if fault is None:
        assert saved["model_stages"]["contract"] == "grounded"
        assert saved["semantic_assessment"]["scope_relation"] == "compatible"
    else:
        assert saved["model_stages"]["contract"] == ("model_timeout" if fault == "model_timeout" else "grounding_rejected")
        assert saved["semantic_assessment"] is None
