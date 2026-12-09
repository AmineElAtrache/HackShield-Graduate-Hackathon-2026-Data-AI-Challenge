import json
from hashlib import sha256
from io import BytesIO

import pytest
from PIL import Image

from src.vericlaim import api, intake, pipeline, store
from test_pdf_upload import ESTIMATE_LINES, anyio_backend, client, native_pdf
from test_step3 import vision_example


pytestmark = pytest.mark.anyio


def photo_bytes(image_format="PNG", *, orientation=None):
    output = BytesIO()
    with Image.new("RGB", (320, 240), "gray") as image:
        options = {}
        if orientation is not None:
            exif = Image.Exif()
            exif[274] = orientation
            options["exif"] = exif
        image.save(output, format=image_format, **options)
    return output.getvalue()


async def upload_photo(client, *, photo=None, mime="image/png", vision=None, estimate=False):
    selected = {"fixture_id": "CLM-SYN-001"}
    data = {}
    if vision is not None:
        selected["vision_run_id"] = vision["run_id"]
        selected["vision_attachment_id"] = vision["attachment_id"]
        data["vision_json"] = json.dumps(vision)
    data["claim_json"] = json.dumps(selected)
    files = {"photo": ("vehicle-image", photo_bytes() if photo is None else photo, mime)}
    if estimate:
        files["estimate"] = ("estimate.pdf", native_pdf(ESTIMATE_LINES), "application/pdf")
    return await client.post("/api/claims/upload", data=data, files=files)


async def test_photo_and_estimate_save_linked_replay_and_scoped_image(client):
    content = photo_bytes()
    vision = {**vision_example("replay"), "width": 320, "height": 240, "image_sha256": sha256(content).hexdigest()}
    response = await upload_photo(client, photo=content, vision=vision, estimate=True)
    assert response.status_code == 200, response.text
    result = response.json()
    run_id = response.headers["X-Run-Id"]
    assert result["document"]["status"] == "extracted"
    assert result["decision"]["eligible_amount_cents"] == 155_000
    assert "ev-supplied-vision" in result["decision"]["citations"]

    photo = result["photo"]
    assert photo["vision"] == vision
    assert (photo["width"], photo["height"]) == (320, 240)
    assert photo["content_type"] == "image/png"
    evidence = [item for item in result["evidence_store"]["evidences"] if item["source_type"] == "image"]
    assert len(evidence) == 1
    assert evidence[0]["source_ref"] == photo["attachment_id"]
    saved = (await client.get(f"/api/claims/{run_id}")).json()
    assert saved["photo"] == photo
    assert saved["verification"]["status"] == "verified"

    attachment = f"/attachments/{photo['attachment_id']}"
    image_response = await client.get(f"/api/claims/{run_id}{attachment}")
    assert image_response.status_code == 200
    assert image_response.headers["content-type"] == "image/png"
    assert image_response.headers["x-content-type-options"] == "nosniff"
    assert "content-disposition" not in image_response.headers
    with Image.open(BytesIO(image_response.content)) as image:
        assert image.size == (photo["width"], photo["height"])
    other_id = store.save_run(api.DB_PATH, pipeline.evaluate_claim(api.DATA_ROOT, "CLM-SYN-002"))
    denied = await client.get(f"/api/claims/{other_id}{attachment}")
    assert denied.status_code == 404
    assert denied.json()["detail"]["code"] == "attachment_not_found"


@pytest.mark.parametrize("status", ["model_unavailable", "low_quality"])
async def test_new_photo_without_usable_vision_does_not_reuse_fixture_image(client, status):
    vision = None
    if status == "low_quality":
        vision = {**vision_example("low-quality"), "width": 320, "height": 240}
    response = await upload_photo(client, vision=vision)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["photo"]["vision"] == vision
    assert result["document"] is None
    assert result["decision"]["profile"] == "fixture"
    assert result["decision"]["route"] == "human_review"
    assert result["decision"]["eligible_amount_cents"] is None
    assert f"vision_{status}" in result["evidence_store"]["consistency"]["issues"]
    evidence_ids = [item["evidence_id"] for item in result["evidence_store"]["evidences"]]
    assert "ev-repair-total" in evidence_ids
    assert not any(evidence_id.startswith("ev-fixture-image-") for evidence_id in evidence_ids)


async def test_photo_is_served_in_the_vision_coordinate_system(client):
    vision = {**vision_example("replay"), "width": 240, "height": 320}
    response = await upload_photo(
        client, photo=photo_bytes("JPEG", orientation=6), mime="image/jpeg", vision=vision,
    )
    assert response.status_code == 200, response.text
    photo = response.json()["photo"]
    run_id = response.headers["X-Run-Id"]
    image_response = await client.get(f"/api/claims/{run_id}/attachments/{photo['attachment_id']}")
    with Image.open(BytesIO(image_response.content)) as image:
        assert image.size == (240, 320)
        assert image.getexif().get(274) is None


async def test_photo_with_incompatible_vision_dimensions_is_rejected(client):
    response = await upload_photo(client, vision=vision_example("replay"), estimate=True)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "vision_dimensions_mismatch"
    assert not list(api.VAULT_ROOT.glob("*"))


async def test_vision_hash_validates_the_exact_uploaded_photo(client):
    vision = {**vision_example("replay"), "width": 320, "height": 240, "image_sha256": "0" * 64}
    response = await upload_photo(client, vision=vision)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "vision_image_mismatch"
    assert not list(api.VAULT_ROOT.glob("*"))


async def test_photo_mime_must_match_decoded_format(client):
    response = await upload_photo(client, mime="image/webp")
    assert response.status_code == 415
    assert response.json()["detail"]["code"] == "photo_type_mismatch"


async def test_oversized_photo_is_rejected(client, monkeypatch):
    monkeypatch.setattr(intake, "MAX_PHOTO_BYTES", 100)
    response = await upload_photo(client)
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "photo_too_large"
    assert not list(api.VAULT_ROOT.glob("*"))


async def test_upload_removes_both_attachments_if_verification_cannot_publish(client, monkeypatch):
    def unavailable(*args, **kwargs):
        raise api.VerifierUnavailable("test")

    monkeypatch.setattr(api, "verify_decision", unavailable)
    response = await upload_photo(client, estimate=True)
    assert response.status_code == 503
    assert not list(api.VAULT_ROOT.glob("*"))
