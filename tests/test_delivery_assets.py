import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image
from pypdf import PdfReader

from src.vericlaim.audio import validate_wav
from src.vericlaim.verifier import canonical_digest
from src.vericlaim.vision import VisionResult


ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "demo"


def test_darija_samples_match_upload_format_and_cover_each_claim():
    folder = DEMO / "darija"
    manifest = json.loads((folder / "transcripts.json").read_text(encoding="utf-8"))
    claims = json.loads((ROOT / "data/synthetic-dataset/claims.json").read_text(encoding="utf-8"))
    expected = {(c["claim_id"], role) for c in claims for role in ("claimant", "assistant")}
    assert sorted((s["claim_id"], s["role"]) for s in manifest["samples"]) == sorted(expected)
    for sample in manifest["samples"]:
        wav = validate_wav((folder / sample["file"]).read_bytes())
        assert wav.sample_rate == 24_000
        assert wav.duration_ms > 0
        assert sample["text"].strip()


@pytest.mark.parametrize(
    "case_name,record_name,photo_path,sidecar_name,pdf_name,pdf_hash",
    [
        ("semantic_verified", "accepted-case.json", "web/public/damage-sample.webp",
         "vision-replay.json", "estimate-semantic.pdf",
         "bcb27cdcb8a4cbad6f680ee2f4b16cbca8dd51ce0494e7ef4262eb7b487fc166"),
        ("low_quality", "review-case.json", "demo/photo-low-quality.webp",
         "vision-low-quality.json", "estimate.pdf",
         "3b14219a8608458e0d1cfcea4e9824329e6026cab0ea05ca8f1e91eebb1c8561"),
    ],
)
def test_saved_case_matches_its_original_evidence(
    case_name, record_name, photo_path, sidecar_name, pdf_name, pdf_hash,
):
    case = json.loads((DEMO / record_name).read_text(encoding="utf-8"))
    report = json.loads((ROOT / "results/release-smoke.json").read_text(encoding="utf-8"))
    run = next(r for r in report["audited_isolated_cases"] if r["case"] == case_name)
    receipt = case["verification"]
    assert receipt["status"] == "verified"
    assert receipt["run_id"] == run["run_id"]
    assert receipt["decision_sha256"] == canonical_digest(case["decision"])
    assert case["decision"]["route"] == run["route"]
    assert case["decision"]["eligible_amount_cents"] == run["eligible_amount_cents"]
    assert case["model_stages"] == run["model_stages"]

    vision = VisionResult.model_validate_json((DEMO / sidecar_name).read_bytes())
    assert vision.model_dump(mode="json") == case["photo"]["vision"]
    assert vision.image_sha256 == hashlib.sha256((ROOT / photo_path).read_bytes()).hexdigest()
    with Image.open(ROOT / photo_path) as image:
        assert image.size == (vision.width, vision.height)

    pdf = DEMO / pdf_name
    assert hashlib.sha256(pdf.read_bytes()).hexdigest() == pdf_hash
    page_text = PdfReader(pdf, strict=True).pages[0].extract_text()
    evidence = {item["evidence_id"]: item for item in case["evidence_store"]["evidences"]}
    for evidence_id in ("ev-repair-date", "ev-repair-scope", "ev-repair-total"):
        field = evidence[evidence_id]
        span = field["attributes"]["source_span"]
        attachment, line = field["source_ref"].split("#page=1&line=")
        assert attachment == case["document"]["attachment_id"]
        assert span["page_number"] == 1
        cited_text = page_text[span["start_offset"]:span["end_offset"]]
        assert cited_text and cited_text == page_text.splitlines()[int(line) - 1]
