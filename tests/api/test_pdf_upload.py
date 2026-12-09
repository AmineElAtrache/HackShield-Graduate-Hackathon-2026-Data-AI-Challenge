import json
from io import BytesIO

import httpx
import pytest
from pypdf import PdfReader

from src.vericlaim import api, intake


pytestmark = pytest.mark.anyio

CLAIM_JSON = json.dumps({"fixture_id": "CLM-SYN-001"})
TOTAL = "Montant total TTC: 1 850,00 EUR"
ESTIMATE_LINES = [
    "DOCUMENT SYNTHETIQUE - DEVIS DE REPARATION",
    "Zone: aile avant gauche et portiere avant gauche",
    "Date du devis: 2026-11-18",
    "Pieces: 1000,00 EUR",
    "Main-d'oeuvre: 500,00 EUR",
    "Sous-total: 1500,00 EUR",
    "TVA: 350,00 EUR",
    TOTAL,
]


def native_pdf(lines: list[str]) -> bytes:
    """Build a single-page synthetic PDF with a real, searchable text layer."""
    commands = [b"BT /F1 11 Tf 72 720 Td 18 TL"]
    for line in lines:
        text = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        commands.append(f"({text}) Tj T*".encode("ascii"))
    commands.append(b"ET")
    content = b"\n".join(commands)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(content)} >>\nstream\n".encode("ascii")
        + content
        + b"\nendstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode("ascii") + obj + b"\nendobj\n")
    startxref = len(pdf)
    size = len(objects) + 1
    pdf.extend(f"xref\n0 {size}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{startxref}\n%%EOF\n".encode("ascii")
    )
    return bytes(pdf)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "VAULT_ROOT", tmp_path / "pdf-vault")
    transport = httpx.ASGITransport(app=api.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as test_client:
        yield test_client


async def upload_estimate(client, content, claim_json=CLAIM_JSON):
    return await client.post(
        "/api/claims/upload",
        data={"claim_json": claim_json},
        files={"estimate": ("client-estimate.pdf", content, "application/pdf")},
    )


async def test_native_pdf_uses_explicit_total_and_page_spans(client):
    content = native_pdf(ESTIMATE_LINES)
    response = await upload_estimate(client, content)

    assert response.status_code == 200, response.text
    result = response.json()
    decision, store, document = result["decision"], result["evidence_store"], result["document"]
    assert decision["claim_id"] == store["claim_id"] == "CLM-SYN-001"
    assert decision["profile"] == "native_pdf"
    assert decision["route"] == "automatic"
    assert decision["eligible_amount_cents"] == 155_000
    assert {"C-01", "C-05", "ev-repair-total"} <= set(decision["citations"])
    assert document["status"] == "extracted"
    assert document["reason"] is None
    assert (api.VAULT_ROOT / f'{document["attachment_id"]}.pdf').read_bytes() == content

    repairs = {
        entry["evidence_id"]: entry
        for entry in store["evidences"]
        if entry["source_type"] == "pdf"
    }
    expected_lines = {
        "ev-repair-date": "Date du devis: 2026-11-18",
        "ev-repair-total": TOTAL,
        "ev-repair-scope": "Zone: aile avant gauche et portiere avant gauche",
    }
    assert set(repairs) == set(expected_lines)
    assert repairs["ev-repair-total"]["attributes"]["amount_cents"] == 185_000
    page_text = PdfReader(BytesIO(content)).pages[0].extract_text()
    for evidence_id, entry in repairs.items():
        assert entry["source_ref"].startswith(f'{document["attachment_id"]}#page=1&line=')
        assert "client-estimate.pdf" not in entry["source_ref"]
        span = entry["attributes"]["source_span"]
        assert span["page_number"] == 1
        start, end = span["start_offset"], span["end_offset"]
        assert 0 <= start < end
        assert page_text[start:end] == expected_lines[evidence_id]
    assert any(
        entry["source_type"] == "image" and entry["attributes"]["profile"] == "fixture_annotation"
        for entry in store["evidences"]
    )


async def test_native_pdf_contradictions_keep_existing_fraud_review_rules(client):
    response = await upload_estimate(
        client, native_pdf(ESTIMATE_LINES), claim_json='{"fixture_id":"CLM-SYN-003"}'
    )

    assert response.status_code == 200, response.text
    result = response.json()
    decision = result["decision"]
    assert result["document"]["status"] == "extracted"
    assert decision["route"] == "fraud_review"
    assert decision["fraud_score"] == pytest.approx(0.60)
    assert "c04_material_packet_conflict" in decision["route_reasons"]
    assert {"C-04", "ev-repair-date", "ev-repair-total"} <= set(decision["citations"])
    assert decision["eligible_amount_cents"] is None


@pytest.mark.parametrize(
    "content,reason",
    [
        (native_pdf([*ESTIMATE_LINES, "Montant total TTC: 2500 EUR"]), "estimate_ambiguous"),
        (native_pdf([*ESTIMATE_LINES[:-1], "Montant total TTC: 1850 USD"]), "estimate_invalid_fields"),
        (native_pdf(ESTIMATE_LINES[:-1]), "estimate_missing_fields"),
        (native_pdf([]), "ocr_required"),
        (b"%PDF-1.4\nunreadable synthetic file\n", "document_unreadable"),
    ],
    ids=["ambiguous-total", "non-eur", "missing-total", "no-text-layer", "unreadable-pdf"],
)
async def test_unusable_pdf_routes_to_review_without_falling_back_to_txt(client, content, reason):
    response = await upload_estimate(client, content)

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["document"]["status"] == "needs_review"
    assert result["document"]["reason"] == reason
    decision = result["decision"]
    assert decision["profile"] == "native_pdf"
    assert decision["route"] == "human_review"
    assert decision["eligible_amount_cents"] is None
    assert "C-03" in decision["citations"]
    sources = {entry["source_type"] for entry in result["evidence_store"]["evidences"]}
    assert {"form", "image", "contract"} <= sources
    assert "pdf" not in sources


async def test_upload_rejects_content_without_pdf_header(client):
    response = await upload_estimate(client, b"rendering test: this is plain text")

    assert response.status_code == 415, response.text


async def test_upload_rejects_an_over_limit_pdf_without_saving_it(client, monkeypatch):
    monkeypatch.setattr(intake, "MAX_PDF_BYTES", 100)

    response = await upload_estimate(client, native_pdf(ESTIMATE_LINES))

    assert response.status_code == 413, response.text
    assert not list(api.VAULT_ROOT.glob("*.pdf"))


@pytest.mark.parametrize(
    "claim_json",
    ["{", '{"fixture_id":"CLM-SYN-001","data_root":"untrusted"}'],
    ids=["malformed", "extra-field"],
)
async def test_upload_rejects_invalid_claim_json(client, claim_json):
    response = await upload_estimate(client, native_pdf(ESTIMATE_LINES), claim_json=claim_json)

    assert response.status_code == 422, response.text
