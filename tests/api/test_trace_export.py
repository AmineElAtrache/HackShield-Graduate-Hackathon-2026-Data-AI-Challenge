import copy

import pytest

from src.vericlaim.specialists.vision.export import export_result
from src.vericlaim.vision import VisionResult


def test_v1_caps_regions_without_rebinding_uncertain_or_ambiguous_evidence():
    hits = [
        {
            "region_id": f"region-{i}",
            "bbox_xyxy": [0.2, 0.3, 0.4, 0.5],
            "label": "dent",
            "confidence": (i + 1) / 25,
            "model_revision": "det-v1",
        }
        for i in range(25)
    ]

    def observation(region, uncertain=False):
        return {
            "region_id": region,
            "damage": "dent",
            "part": "Left door",
            "visible_severity": "minor",
            "uncertain": uncertain,
        }

    trace = {
        "schema_version": 1,
        "run_id": "run-demo",
        "attachment_id": "att-demo",
        "profile": "live",
        "status": "ok",
        "width": 200,
        "height": 120,
        "quality_reasons": [],
        "content_sha256": "a" * 64,
        "timings_ms": {"total": 1.5},
        "semantic_revision": "vl-v1",
        "detections": hits,
        "evidences": [],
        "semantic_observations": [
            observation("region-0"),
            observation("region-1", True),
            observation("region-2"),
            observation("region-2"),
            observation("region-3"),
            observation("full"),
        ],
    }
    original = copy.deepcopy(trace)
    result = export_result(trace)
    assert VisionResult.model_validate_json(result.model_dump_json()) == result
    assert trace == original
    assert [r.region_index for r in result.detections] == list(range(24, 0, -1))
    assert [(o.region_index, o.strategy, o.vehicle_part) for o in result.semantic_observations] == [
        (3, "targeted_crop", "left_door"),
        (None, "full_image", "left_door"),
    ]
    trace["semantic_observations"].append(observation("region-404"))
    with pytest.raises(ValueError):
        export_result(trace)
