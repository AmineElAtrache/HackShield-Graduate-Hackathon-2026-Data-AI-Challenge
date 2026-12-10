"""Verify the frozen B4–B5 captures against a running local API on either workstation."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from eval.vision.mvp_smoke import exercise
from src.vericlaim.vision import VisionResult
from src.vericlaim.vision_smoke import prepare_bundle


def load_captures(bundle, photo):
    manifest = json.loads((ROOT / "eval/vision/manifest.json").read_text(encoding="utf-8"))
    photo_hash = sha256(photo.read_bytes()).hexdigest()
    if photo_hash != manifest["demo_photo_sha256"]:
        raise ValueError("The original photo does not match the project's frozen photo.")

    hashes = {}
    captures = {}
    for name in ("live", "replay", "degraded"):
        filename = f"{name}-v1.json"
        content = (bundle / filename).read_bytes()
        hashes[filename] = sha256(content).hexdigest()
        captures[name] = VisionResult.model_validate_json(content)
    live, replay, degraded = (captures[key] for key in ("live", "replay", "degraded"))
    if live.profile != "live" or replay.profile != "replay" or live.run_id == replay.run_id:
        raise ValueError("Expected distinct live and replay runs.")
    if live.status != "ok" or live.image_sha256 != photo_hash:
        raise ValueError("The live capture must contain the result for the frozen photograph.")
    fields = {"run_id", "profile"}
    if live.model_dump(exclude=fields) != replay.model_dump(exclude=fields):
        raise ValueError("The replay changed the recorded live evidence.")
    detector = next(row for row in manifest["models"] if row["name"] == manifest["selected"])
    if {r.model_version for r in live.detections} != {detector["sha256"]}:
        raise ValueError("Detector revisions differ from the frozen manifest.")
    if {o.model_version for o in live.semantic_observations} != {manifest["qwen"]["digest"]}:
        raise ValueError("Interpreter revisions differ from the frozen manifest.")
    degraded_hash = sha256((bundle / "degraded.jpg").read_bytes()).hexdigest()
    if (
        degraded.image_sha256 != degraded_hash or degraded_hash == photo_hash
        or degraded.profile != "live" or degraded.status != "low_quality"
        or "small_image" not in degraded.quality_reasons
    ):
        raise ValueError("The degraded capture must bind the small-image result to its own photo.")
    hashes["degraded.jpg"] = degraded_hash
    return captures, photo_hash, hashes


def git_output(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True, help="Private captured case directory")
    parser.add_argument("--photo", type=Path, help="Frozen original JPEG (default: BUNDLE/photo.jpg)")
    parser.add_argument("--api", default="http://127.0.0.1:18200")
    parser.add_argument("--output-dir", type=Path, required=True, help="Directory for this run's report")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Use ordinary Python mode so the shared claim assertions run.")
    address = httpx.URL(args.api)
    if address.scheme not in {"http", "https"} or address.host not in {"127.0.0.1", "::1", "localhost"}:
        parser.error("The frozen claim rehearsal uses the API on this workstation's loopback interface.")
    report_path = args.output_dir / "api-report.json"
    if report_path.exists():
        parser.error(f"{report_path} already exists. Select a fresh output directory for this run.")
    photo = args.photo or args.bundle / "photo.jpg"
    captures, photo_hash, hashes = load_captures(args.bundle, photo)
    cases = {}
    report = {
        "checkout_commit": git_output("rev-parse", "HEAD"),
        "worktree_dirty": bool(git_output("status", "--porcelain")),
        "host_id": sha256(platform.node().casefold().encode("utf-8")).hexdigest()[:16],
        "platform": platform.platform(),
        "tested_at_utc": datetime.now(timezone.utc).isoformat(),
        "api": str(address),
        "photo_sha256": photo_hash,
        "capture_sha256": hashes,
        "mode": "upload_saved_captures",
        "cases": cases,
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as folder, httpx.Client(base_url=address, trust_env=False, timeout=300) as client:
        prepare_bundle(Path(folder))
        for case in ("live", "replay", "degraded", "mismatch"):
            result = captures["live" if case == "mismatch" else case]
            image = args.bundle / "degraded.jpg" if case in {"degraded", "mismatch"} else photo
            cases[case] = exercise(client, image, result, Path(folder) / "estimate.pdf", case=case)
            if case == "mismatch":
                cases[case].update(http_status=422, code="vision_image_mismatch")
            print(f"{case} passed")
    report["status"] = "passed"
    with report_path.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2)
        output.write("\n")
    print(f"API report saved to {report_path}")


if __name__ == "__main__":
    main()
