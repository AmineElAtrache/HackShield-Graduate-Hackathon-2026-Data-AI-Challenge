from copy import deepcopy

from src.vericlaim.specialists.vision.export import export_result
from src.vericlaim.vision import vision_evidence


def trace_with_regions():
    return {
        "schema_version": 1,
        "run_id": "synthetic-export",
        "attachment_id": "synthetic-photo",
        "profile": "live",
        "status": "ok",
        "width": 640,
        "height": 480,
        "content_sha256": "a" * 64,
        "quality_reasons": [],
        "detections": [
            {"region_id": f"region-{index}", "bbox_xyxy": [0.1, 0.1, 0.8, 0.8],
             "confidence": 0.95 if index == 26 else 0.6, "label": "dent", "model_revision": "ml2-v1"}
            for index in range(27)
        ],
        "semantic_revision": "qwen-v1",
        "semantic_observations": [],
        "evidences": [],
        "timings_ms": {"total": 123.0},
    }


def observation(region, *, damage="dent", uncertain=False):
    return {
        "region_id": region, "part": "Rear left door", "damage": damage,
        "visible_severity": "minor", "uncertain": uncertain,
    }


def test_export_caps_regions_without_moving_crops_or_hiding_disagreement():
    trace = trace_with_regions()
    trace["semantic_observations"] = [
        observation("region-0", damage="scratch"),
        observation("region-1", uncertain=True),
        observation("region-2"),
        observation("region-2", damage="scratch"),
        observation("region-3", uncertain=None),
        observation("region-23"),
        observation("full"),
    ]
    original = deepcopy(trace)

    result = export_result(trace)

    assert result.image_sha256 == trace["content_sha256"]
    assert [region.region_index for region in result.detections] == [26, *range(23)]
    assert [(item.region_index, item.strategy, item.damage_type) for item in result.semantic_observations] == [
        (0, "targeted_crop", "scratch"),
        (None, "full_image", "dent"),
    ]
    evidence = vision_evidence(result)
    assert evidence.attributes["disagreed_regions"] == [0]
    assert evidence.attributes["observed_damage_parts"] == []
    assert trace == original


def test_export_keeps_at_most_twenty_four_eligible_observations_in_trace_order():
    trace = trace_with_regions()
    trace["semantic_observations"] = [
        observation("region-23"), observation("full"),
        *(observation(f"region-{index}") for index in range(23)),
        observation("region-26"),
    ]

    result = export_result(trace)

    assert [item.region_index for item in result.semantic_observations] == [None, *range(23)]
