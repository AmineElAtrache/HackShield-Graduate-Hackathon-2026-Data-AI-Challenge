"""Export a private detector trace to Amine's strict VisionResult v1 sidecar."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re

from ...vision import VisionResult
from .replay import validate_result


def export_result(trace):
    validate_result(trace)
    if trace.get("content_sha256") is None:
        raise ValueError("A photo SHA-256 is required to export a vision trace.")
    # Keep detector order for ties. Never reassign a crop to another region.
    hits = sorted(trace["detections"], key=lambda hit: -hit["confidence"])[:24]
    indices = {hit["region_id"]: int(hit["region_id"].removeprefix("region-")) for hit in hits}
    detections = [
        {
            "region_index": indices[h["region_id"]],
            "damage_type": h["label"],
            "bbox_xyxy": h["bbox_xyxy"],
            "detector_score": h["confidence"],
            "model_version": h["model_revision"],
        }
        for h in hits
    ]
    observations = []
    counts = Counter(o["region_id"] for o in trace["semantic_observations"])
    for item in trace["semantic_observations"]:
        region = item["region_id"]
        full = region == "full"
        if not full and (region not in indices or counts[region] != 1):
            continue
        if item.get("uncertain") is not False or len(observations) == 24:
            continue
        part = re.sub(r"[^a-z0-9]+", "_", item["part"].lower()).strip("_")
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", part):
            part = "unknown"
        observations.append(
            {
                "region_index": None if full else indices[region],
                "vehicle_part": part,
                "damage_type": item["damage"],
                "visible_severity": item["visible_severity"],
                "strategy": "full_image" if full else "targeted_crop",
                "model_version": trace["semantic_revision"],
            }
        )
    return VisionResult.model_validate(
        {
            **{
                k: trace[k]
                for k in (
                    "schema_version",
                    "run_id",
                    "attachment_id",
                    "profile",
                    "status",
                    "width",
                    "height",
                    "quality_reasons",
                )
            },
            "image_sha256": trace["content_sha256"],
            "detections": detections,
            "semantic_observations": observations,
            "elapsed_ms": trace["timings_ms"].get("total"),
        }
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("sidecar", type=Path)
    args = parser.parse_args()
    if args.trace.resolve() == args.sidecar.resolve():
        parser.error("Choose a separate output path to preserve the private trace.")
    result = export_result(json.loads(args.trace.read_text(encoding="utf-8")))
    args.sidecar.write_text(result.model_dump_json(indent=2), encoding="utf-8")
