"""Exercise the merged claim API using hash-bound real-image sidecars. Keep case IDs local."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

import httpx
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from src.vericlaim.specialists.vision.export import export_result
from src.vericlaim.verifier import canonical_digest
from src.vericlaim.vision import VisionResult
from src.vericlaim.vision_smoke import prepare_bundle


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def exercise(client, photo, result, estimate, *, case):
    data = {
        "vision_json": result.model_dump_json(),
        "claim_json": json.dumps(
            {
                "fixture_id": "CLM-SYN-001",
                "vision_run_id": result.run_id,
                "vision_attachment_id": result.attachment_id,
            }
        ),
    }
    files = {
        "photo": ("damage.jpg", photo.read_bytes(), "image/jpeg"),
        "estimate": ("estimate.pdf", estimate.read_bytes(), "application/pdf"),
    }
    response = client.post("/api/claims/upload", data=data, files=files)
    if case == "mismatch":
        assert (
            response.status_code == 422
            and response.json()["detail"]["code"] == "vision_image_mismatch"
        )
        return {"rejected": True}
    response.raise_for_status()
    run_id = response.headers["X-Run-Id"]
    path = "/api/claims/" + run_id
    saved = client.get(path).raise_for_status().json()
    assert saved["photo"]["vision"] == result.model_dump(mode="json")
    assert client.get(path + "/attachments/" + saved["photo"]["attachment_id"]).is_success
    assert saved["verification"]["run_id"] == run_id
    assert saved["verification"]["decision_sha256"] == canonical_digest(saved["decision"])
    assert saved["verification"]["status"] == "verified"
    assert saved["decision"]["route"] == "human_review"
    assert saved["decision"]["eligible_amount_cents"] is None
    if case == "degraded":
        assert result.profile == "live" and result.status == "low_quality"
        assert not result.detections and not result.semantic_observations
    else:
        assert result.profile == case and result.status == "ok"
        assert {hit.region_index for hit in result.detections} == {0, 1, 2}
        assert sorted(
            obs.region_index for obs in result.semantic_observations if obs.strategy == "targeted_crop"
        ) == [0, 1]
        assert len(result.semantic_observations) == 2
    return {
        "run_id": run_id,
        "profile": result.profile,
        "status": result.status,
        "regions": len(result.detections),
        "observations": len(result.semantic_observations),
        "route": saved["decision"]["route"],
        "receipt": "verified",
        "stages": saved["model_stages"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:18200")
    parser.add_argument("--assisted", action="store_true")
    parser.add_argument("--trace-dir", type=Path, default=ROOT / "data/raw/vision/demo")
    parser.add_argument(
        "--vision-python", type=Path, default=ROOT / "data/raw/vision-cpu/Scripts/python.exe"
    )
    args = parser.parse_args()
    base = ROOT / "data/raw/vision"
    folder = ROOT / "data/raw/mvp-integration/inputs"
    prepare_bundle(folder)
    digest = read(ROOT / "eval/vision/manifest.json")["demo_photo_sha256"]
    photo = base / "prepared/development" / (digest + ".jpg")
    if not args.assisted:
        with Image.open(photo) as original:
            small = ImageOps.exif_transpose(original).convert("RGB")
            small.thumbnail((32, 32))
            small.save(folder / "degraded.jpg")
        subprocess.run(
            [
                str(args.vision_python),
                str(ROOT / "eval/vision/infer.py"),
                str(folder / "degraded.jpg"),
                "--device",
                "dml",
                "--checkpoint",
                str(base / "ml2.pt"),
                "--output",
                str(folder / "degraded-trace.json"),
            ],
            check=True,
        )
    cases = {}
    with httpx.Client(base_url=args.api, timeout=300, trust_env=False) as client:
        for name in ["live"] if args.assisted else ["live", "replay", "degraded", "mismatch"]:
            source = (
                folder / "degraded-trace.json"
                if name == "degraded"
                else args.trace_dir
                / ("replay-hybrid.json" if name == "replay" else "live-hybrid.json")
            )
            result = export_result(read(source))
            sidecar = folder / (name + "-v1.json")
            sidecar.write_text(result.model_dump_json(indent=2), encoding="utf-8")
            result = VisionResult.model_validate_json(sidecar.read_bytes())
            image = folder / "degraded.jpg" if name in ("degraded", "mismatch") else photo
            estimate = folder / ("estimate-semantic.pdf" if args.assisted else "estimate.pdf")
            cases[name] = exercise(client, image, result, estimate, case=name)
            if args.assisted:
                stages = cases[name]["stages"] or {}
                assert {"document", "proposal", "contract"} <= stages.keys(), (
                    "The assisted rehearsal requires all three text-model stage outcomes."
                )
    filename = "assisted.json" if args.assisted else "uploads.json"
    (folder.parent / filename).write_text(json.dumps(cases, indent=2))
    print(json.dumps(cases))


if __name__ == "__main__":
    main()
