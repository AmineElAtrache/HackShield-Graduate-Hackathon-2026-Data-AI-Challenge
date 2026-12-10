import copy

import pytest

from src.vericlaim.specialists.vision.export import export_result
from src.vericlaim.vision import VisionResult


@pytest.fixture
def trace():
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

    return {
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


def test_v1_caps_regions_without_rebinding_uncertain_or_ambiguous_evidence(trace):
    original = copy.deepcopy(trace)
    result = export_result(trace)
    assert VisionResult.model_validate_json(result.model_dump_json()) == result
    assert trace == original
    assert [r.region_index for r in result.detections] == list(range(24, 0, -1))
    assert [(o.region_index, o.strategy, o.vehicle_part) for o in result.semantic_observations] == [
        (3, "targeted_crop", "left_door"),
        (None, "full_image", "left_door"),
    ]
    trace["semantic_observations"][0]["region_id"] = "region-404"
    with pytest.raises(ValueError):
        export_result(trace)


@pytest.mark.parametrize("profile", ["live", "replay"])
def test_score_tie_at_region_limit_keeps_order_and_provenance(trace, profile):
    trace["profile"] = profile
    for hit in trace["detections"]:
        hit["confidence"] = 0.75
    trace["detections"].reverse()
    crop = trace["semantic_observations"][0]
    trace["semantic_observations"] = [crop, {**crop, "region_id": "region-24", "damage": "tear"}]
    trace["configuration"] = {"device": "private-device"}
    trace["timings_ms"]["semantics"] = 1.1

    sidecar = VisionResult.model_validate_json(export_result(trace).model_dump_json())
    assert [region.region_index for region in sidecar.detections] == list(range(24, 0, -1))
    assert sidecar.profile == profile
    assert sidecar.run_id == trace["run_id"]
    assert sidecar.attachment_id == trace["attachment_id"]
    assert sidecar.image_sha256 == trace["content_sha256"]
    assert sidecar.elapsed_ms == 1.5
    assert sidecar.detections[0].model_version == "det-v1"
    assert sidecar.detections[0].damage_type == "dent"
    (observation,) = sidecar.semantic_observations
    assert (observation.region_index, observation.model_version, observation.damage_type) == (24, "vl-v1", "tear")
    assert {"configuration", "timings_ms", "evidences"}.isdisjoint(sidecar.model_dump())


def test_only_explicitly_certain_observations_consume_the_api_limit(trace):
    full_image = trace["semantic_observations"][-1]
    observations = [{**full_image, "part": f"Part {i}"} for i in range(28)]
    del observations[0]["uncertain"]
    observations[1]["uncertain"] = None
    observations[2]["uncertain"] = True
    trace["semantic_observations"] = observations

    result = export_result(trace)
    assert [item.vehicle_part for item in result.semantic_observations] == [
        f"part_{i}" for i in range(3, 27)
    ]
    assert all(
        item.region_index is None and item.strategy == "full_image"
        for item in result.semantic_observations
    )


@pytest.mark.parametrize("profile", ["live", "replay"])
@pytest.mark.parametrize("missing", [False, True])
def test_private_trace_requires_photo_digest(trace, profile, missing):
    trace.update(profile=profile, content_sha256=None)
    if missing:
        del trace["content_sha256"]
    with pytest.raises(ValueError, match="photo SHA-256"):
        export_result(trace)
