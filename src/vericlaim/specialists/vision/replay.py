"""Validate recorded image evidence and replay the frozen demo offline."""
import argparse
import copy
import hashlib
import json
import re
import uuid
from pathlib import Path


def validate_result(result):
    status=result.get("status")
    if result.get("schema_version")!=1 or status not in {
        "ok","no_detection","low_quality","model_unavailable","extraction_failed","timeout"}:
        raise ValueError("invalid vision result header")
    if result.get("profile") not in {"live","fixture","replay"}:raise ValueError("invalid vision profile")
    regions=set()
    for hit in result["detections"]:
        region=hit["region_id"]
        x,y,u,v=hit["bbox_xyxy"]
        if (region in regions or not re.fullmatch(r"region-[0-9]+",region) or
                not (0<=x<u<=1 and 0<=y<v<=1 and 0<=hit["confidence"]<=1)):
            raise ValueError("invalid detection")
        regions.add(region)
    if status in {"low_quality","no_detection","model_unavailable","timeout"} and regions:
        raise ValueError("unexpected detector output for status")
    ids=set()
    for ev in result["evidences"]:
        if ev["source_type"]!="image" or ev["evidence_id"] in ids or not re.fullmatch(r"ev-[a-z0-9-]+",ev["evidence_id"]):
            raise ValueError("invalid image evidence ID")
        ids.add(ev["evidence_id"])
        if not 0<=ev["confidence"]<=1:raise ValueError("invalid evidence confidence")
    for obs in result["semantic_observations"]:
        if obs["region_id"] not in regions|{"full"}:raise ValueError("semantic region missing")
    return result


def replay(result, photo, expected_revision, expected_configuration=None):
    with photo.open("rb") as stream:
        sha=hashlib.file_digest(stream,"sha256").hexdigest()
    if result.get("content_sha256")!=sha or result.get("detector_sha256")!=expected_revision:
        raise ValueError("replay photo or detector revision mismatch")
    if result.get("configuration") != expected_configuration:
        raise ValueError("replay adapter configuration mismatch")
    output=copy.deepcopy(validate_result(result))
    output.update(profile="replay",recorded_run_id=output["run_id"],run_id=uuid.uuid4().hex)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("photo", type=Path)
    parser.add_argument("recording", type=Path)
    parser.add_argument("--manifest", type=Path, default=Path("eval/vision/manifest.json"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text())
    revision = next(m["sha256"] for m in manifest["models"] if m["name"] == manifest["selected"])
    result = replay(json.loads(args.recording.read_text()), args.photo, revision, manifest["demo_configuration"])
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(json.dumps(result, indent=2))
    print(result["profile"], result["status"], len(result["detections"]), "regions")
