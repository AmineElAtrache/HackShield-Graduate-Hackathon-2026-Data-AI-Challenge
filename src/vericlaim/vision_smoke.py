"""Prepare and verify a synthetic photo, estimate, and VisionResult replay."""

import argparse
import json
import sys
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from time import perf_counter

from PIL import Image, ImageFilter
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from .verifier import canonical_digest
from .vision import VisionResult


ROOT = Path(__file__).resolve().parents[2]
SOURCE_PHOTO = ROOT / "web" / "public" / "damage-sample.webp"
FIXTURE_ID = "CLM-SYN-001"

NATIVE_ESTIMATE = (
    "DOCUMENT SYNTHETIQUE - DEVIS DE REPARATION",
    "Zone: portiere arriere gauche",
    "Date du devis: 2026-11-18",
    "Pieces: 1000 EUR",
    "Main-d'oeuvre: 500 EUR",
    "Sous-total: 1500 EUR",
    "TVA: 350 EUR",
    "Montant total TTC: 1850 EUR",
)
SEMANTIC_ESTIMATE = (
    "Estimate date: 2026-11-18",
    "Repair scope: portiere arriere gauche",
    "Parts: 1000 EUR",
    "Labor: 500 EUR",
    "Subtotal: 1500 EUR",
    "Tax: 350 EUR",
    "Grand total incl. VAT: 1850 EUR",
)


@dataclass(frozen=True)
class ReplayCase:
    name: str
    photo: str
    sidecar: str
    route: str
    amount_cents: int | None


SUCCESS = ReplayCase("replay", "photo.webp", "vision-replay.json", "automatic", 155_000)
DEGRADED = ReplayCase(
    "low_quality", "photo-low-quality.webp", "vision-low-quality.json", "human_review", None,
)


def _write_estimate(path: Path, lines: tuple[str, ...]) -> None:
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    helvetica = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): helvetica}),
    })
    visible_text = ["BT /F1 14 Tf 72 720 Td 24 TL"]
    for line in lines:
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        visible_text.append(f"({escaped}) Tj T*")
    visible_text.append("ET")
    stream = DecodedStreamObject()
    stream.set_data("\n".join(visible_text).encode("ascii"))
    page.replace_contents(stream)
    writer.write(path)


def _write_sidecar(directory: Path, case: ReplayCase, dimensions: tuple[int, int]) -> None:
    width, height = dimensions
    # Boxes are hand-authored against the synthetic WebP. Scores are replay placeholders.
    regions = (
        ("dent", (0.06, 0.25, 0.50, 0.60)),
        ("scratch", (0.15, 0.57, 0.90, 0.78)),
    ) if case == SUCCESS else ()
    vision = VisionResult.model_validate({
        "schema_version": 1,
        "run_id": f"run-photo-smoke-{case.name}",
        "attachment_id": f"att-photo-smoke-{case.name}",
        "image_sha256": sha256((directory / case.photo).read_bytes()).hexdigest(),
        "profile": "replay",
        "status": "ok" if case == SUCCESS else "low_quality",
        "width": width,
        "height": height,
        "quality_reasons": [] if case == SUCCESS else ["synthetic_blur"],
        "detections": [
            {
                "region_index": index,
                "damage_type": damage,
                "bbox_xyxy": box,
                "detector_score": 1.0,
                "model_version": "manual-replay-v1",
            }
            for index, (damage, box) in enumerate(regions)
        ],
        "semantic_observations": [
            {
                "region_index": index,
                "vehicle_part": "rear_left_door",
                "damage_type": damage,
                "visible_severity": "moderate",
                "strategy": "targeted_crop",
                "model_version": "manual-replay-v1",
            }
            for index, (damage, _) in enumerate(regions)
        ],
        "elapsed_ms": None,
    })
    (directory / case.sidecar).write_text(vision.model_dump_json(indent=2) + "\n", encoding="utf-8")


def prepare_bundle(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    photo_bytes = SOURCE_PHOTO.read_bytes()
    (directory / SUCCESS.photo).write_bytes(photo_bytes)
    with Image.open(BytesIO(photo_bytes)) as photo:
        _write_sidecar(directory, SUCCESS, photo.size)
        with photo.filter(ImageFilter.GaussianBlur(16)) as blurred:
            blurred.save(directory / DEGRADED.photo, format="WEBP")
        _write_sidecar(directory, DEGRADED, photo.size)
    _write_estimate(directory / "estimate.pdf", NATIVE_ESTIMATE)
    _write_estimate(directory / "estimate-semantic.pdf", SEMANTIC_ESTIMATE)


def _exercise(client, directory: Path, case: ReplayCase, *, semantic: str | None = None) -> dict:
    estimate_name = "estimate-semantic.pdf" if semantic else "estimate.pdf"
    vision_json = (directory / case.sidecar).read_text(encoding="utf-8")
    vision = VisionResult.model_validate_json(vision_json)
    started = perf_counter()
    response = client.post(
        "/api/claims/upload",
        data={
            "claim_json": json.dumps({
                "fixture_id": FIXTURE_ID,
                "vision_run_id": vision.run_id,
                "vision_attachment_id": vision.attachment_id,
            }),
            "vision_json": vision_json,
        },
        files={
            "estimate": (estimate_name, (directory / estimate_name).read_bytes(), "application/pdf"),
            "photo": (case.photo, (directory / case.photo).read_bytes(), "image/webp"),
        },
    )
    elapsed_ms = round((perf_counter() - started) * 1000, 3)
    response.raise_for_status()
    run_id = response.headers["X-Run-Id"]
    case_path = f"/api/claims/{run_id}"
    saved = client.get(case_path).raise_for_status().json()
    photo = saved["photo"]
    attached = client.get(f"{case_path}/attachments/{photo['attachment_id']}").raise_for_status()
    with Image.open(BytesIO(attached.content)) as returned_image:
        dimensions_valid = returned_image.size == (vision.width, vision.height)
    decision, receipt = saved["decision"], saved["verification"]
    stages = saved["model_stages"] or {}
    expected_route = "human_review" if semantic == "fallback" else case.route
    expected_amount = None if semantic == "fallback" else case.amount_cents
    checks = {
        "saved_review_route": decision["route"] == expected_route,
        "exact_payout": decision["eligible_amount_cents"] == expected_amount,
        "decision_receipt": (
            receipt["status"] == "verified" and receipt["run_id"] == run_id
            and receipt["decision_sha256"] == canonical_digest(decision)
        ),
        "verified_document_state": saved["document"]["status"] == (
            "needs_review" if semantic == "fallback" else "extracted"
        ),
        "image_and_sidecar": (
            dimensions_valid and attached.headers["Content-Type"] == photo["content_type"]
            and photo["vision"] == vision.model_dump(mode="json")
        ),
        "photo_evidence": any(
            evidence["source_type"] == "image"
            and evidence["evidence_id"] == "ev-supplied-vision"
            and evidence["attributes"]["status"] == vision.status
            for evidence in saved["evidence_store"]["evidences"]
        ),
    }
    if semantic == "verified":
        checks["semantic_document_validated"] = stages.get("document") == "validated"
        checks["semantic_contract_grounded"] = stages.get("contract") == "grounded"
        checks["semantic_proposal_verified"] = stages.get("proposal") == "verified"
    return {
        "case": f"semantic_{semantic}" if semantic else case.name,
        "run_id": run_id,
        "route": decision["route"],
        "eligible_amount_cents": decision["eligible_amount_cents"],
        "vision_profile": vision.profile,
        "vision_status": vision.status,
        "verification_isolation": receipt["isolation"],
        "model_stages": stages,
        "api_elapsed_ms": elapsed_ms,
        "checks": checks,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw/vision-replay-demo"))
    parser.add_argument("--api", help="Send the cases to an already running local VeriClaim API")
    parser.add_argument(
        "--semantic", choices=("verified", "fallback"),
        help="Also test the semantic estimate with the specified expected outcome",
    )
    args = parser.parse_args()
    if args.semantic and not args.api:
        parser.error("--semantic requires --api")
    prepare_bundle(args.output_dir)
    print(f"Synthetic replay bundle written to {args.output_dir}")
    if not args.api:
        return 0

    import httpx

    try:
        with httpx.Client(base_url=args.api, timeout=240, trust_env=False) as client:
            cases = [_exercise(client, args.output_dir, case) for case in (SUCCESS, DEGRADED)]
            if args.semantic:
                cases.append(_exercise(client, args.output_dir, SUCCESS, semantic=args.semantic))
    except (httpx.HTTPError, ValueError, KeyError, TypeError, OSError) as exc:
        print(f"Smoke test failed: {exc}", file=sys.stderr)
        return 1
    report = {"profile": "synthetic_vision_replay_smoke", "cases": cases}
    report_path = args.output_dir / "smoke-report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for case in cases:
        failed = [name for name, passed in case["checks"].items() if not passed]
        outcome = f"failed {', '.join(failed)}" if failed else "passed"
        print(f"{case['case']}: {case['route']} ({case['run_id']}) {outcome}")
        if failed and case["model_stages"]:
            print(f"  Model stages: {json.dumps(case['model_stages'], sort_keys=True)}")
    print(f"Smoke report written to {report_path}")
    return 0 if all(all(row["checks"].values()) for row in cases) else 1


if __name__ == "__main__":
    sys.exit(main())
