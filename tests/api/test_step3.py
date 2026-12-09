import json
import subprocess
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from src.vericlaim import ocr
from src.vericlaim.vision import VisionResult
from test_pdf_upload import ESTIMATE_LINES, anyio_backend, client, native_pdf, upload_estimate


pytestmark = pytest.mark.anyio
EXAMPLES = Path(__file__).resolve().parents[2] / "contracts" / "examples"


def vision_example(name="ok"):
    return json.loads((EXAMPLES / f"vision-result-{name}.json").read_text(encoding="utf-8"))


def replayed_observation():
    return vision_example("replay")


async def upload_with_vision(client, result, *, run_id=None):
    return await client.post(
        "/api/claims/upload",
        data={
            "claim_json": json.dumps({
                "fixture_id": "CLM-SYN-001",
                "vision_run_id": run_id or result["run_id"],
                "vision_attachment_id": result["attachment_id"],
            }),
            "vision_json": json.dumps(result),
        },
        files={"estimate": ("estimate.pdf", native_pdf(ESTIMATE_LINES), "application/pdf")},
    )


def scanned_pdf():
    output = BytesIO()
    with Image.new("RGB", (1500, 850), "white") as image:
        font = ImageFont.load_default(size=46)
        drawing = ImageDraw.Draw(image)
        for index, line in enumerate(ESTIMATE_LINES):
            drawing.text((80, 85 + 78 * index), line, fill="black", font=font)
        image.save(output, format="PDF", resolution=180.0)
    return output.getvalue()


@pytest.mark.parametrize("name", ["ok", "low-quality", "replay"])
async def test_shared_vision_examples_validate(name):
    VisionResult.model_validate_json(json.dumps(vision_example(name)))


async def test_compatible_supplied_vision_replaces_fixture_image(client):
    response = await upload_with_vision(client, replayed_observation())
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["decision"]["eligible_amount_cents"] == 155000
    assert "ev-supplied-vision" in data["decision"]["citations"]
    images = [e for e in data["evidence_store"]["evidences"] if e["source_type"] == "image"]
    assert len(images) == 1
    assert images[0]["attributes"]["profile"] == "replay"
    assert images[0]["attributes"]["observed_damage_parts"] == [["door", "left"]]


@pytest.mark.parametrize(
    "status", ["low_quality", "no_detection", "timeout", "model_unavailable", "extraction_failed"]
)
async def test_supplied_vision_failure_does_not_reuse_fixture_image(client, status):
    result = vision_example("low-quality")
    result["status"] = status
    response = await upload_with_vision(client, result)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["decision"]["eligible_amount_cents"] is None
    assert data["decision"]["route"] == "human_review"
    assert f"vision_{status}" in data["evidence_store"]["consistency"]["issues"]
    assert not any(e["evidence_id"].startswith("ev-fixture-image") for e in data["evidence_store"]["evidences"])


@pytest.mark.parametrize("change", ["wrong-side", "disagreement"])
async def test_scope_mismatch_or_model_disagreement_goes_to_review(client, change):
    result = replayed_observation()
    observation = result["semantic_observations"][0]
    if change == "wrong-side":
        observation["vehicle_part"] = "front_right_door"
    else:
        observation["damage_type"] = "scratch"
    response = await upload_with_vision(client, result)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["decision"]["route"] == "human_review"
    issues = data["evidence_store"]["consistency"]["issues"]
    assert "repair_scope_unconfirmed" in issues
    if change == "disagreement":
        assert "vision_damage_disagreement" in issues


@pytest.mark.parametrize("change", ["out-of-bounds", "reversed", "unknown-region", "duplicate-region"])
async def test_invalid_vision_payload_returns_422(client, change):
    result = replayed_observation()
    if change == "out-of-bounds":
        result["detections"][0]["bbox_xyxy"][2] = 1.1
    elif change == "reversed":
        result["detections"][0]["bbox_xyxy"][2] = 0.1
    elif change == "duplicate-region":
        result["detections"].append(result["detections"][0].copy())
    else:
        result["semantic_observations"][0]["region_index"] = 4
    response = await upload_with_vision(client, result)
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "invalid_vision_result"


async def test_vision_is_bound_to_supplied_run_and_attachment(client):
    response = await upload_with_vision(client, replayed_observation(), run_id="wrong-run")
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "vision_reference_mismatch"


async def test_actual_scanned_pdf_ocr_retains_source_provenance(client, monkeypatch):
    if ocr.tesseract_binary() is None:
        pytest.skip("Tesseract is not installed")
    monkeypatch.setenv("VERICLAIM_OCR_LANG", "eng")
    response = await upload_estimate(client, scanned_pdf())
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["document"]["status"] == "extracted", data["document"]
    assert data["decision"]["profile"] == "ocr_pdf"
    assert data["decision"]["eligible_amount_cents"] == 155000
    extracted = [e for e in data["evidence_store"]["evidences"] if e["source_type"] == "pdf"]
    assert len(extracted) == 3
    assert all(e["attributes"]["profile"] == "ocr_pdf" for e in extracted)
    assert all(e["attributes"]["source_span"]["page_number"] == 1 for e in extracted)


async def test_scanned_pdf_without_tesseract_preserves_review(client, monkeypatch):
    monkeypatch.setattr(ocr, "tesseract_binary", lambda: None)
    response = await upload_estimate(client, scanned_pdf())
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["document"]["reason"] == "ocr_unavailable"
    assert data["decision"]["route"] == "human_review"
    assert data["decision"]["eligible_amount_cents"] is None


async def test_ocr_timeout_preserves_review(client, monkeypatch):
    real_run = subprocess.run

    def expire(command, *, timeout, **kwargs):
        if command[0] != "tesseract":
            return real_run(command, timeout=timeout, **kwargs)
        assert 0 < timeout <= ocr.OCR_BUDGET_SECONDS
        raise subprocess.TimeoutExpired(command, timeout)

    monkeypatch.setattr(ocr, "tesseract_binary", lambda: "tesseract")
    monkeypatch.setattr(ocr.subprocess, "run", expire)
    response = await upload_estimate(client, scanned_pdf())
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["document"]["reason"] == "ocr_timeout"
    assert data["decision"]["route"] == "human_review"
    assert data["decision"]["eligible_amount_cents"] is None
