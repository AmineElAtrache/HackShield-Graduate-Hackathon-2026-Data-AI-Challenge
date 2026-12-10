"""Validate synthetic vision handoffs and preserve their provenance."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .arbiter import Evidence


VisionId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,96}$")]
ModelRevision = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.:+-]{1,96}$")]
Label = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
UnitValue = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Dimension = Annotated[int, Field(gt=0, le=20000)]
RegionIndex = Annotated[int, Field(ge=0, le=255)]


class DamageRegion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    region_index: RegionIndex
    damage_type: Label
    # Saved reviews round-trip JSON arrays through SQLite before validation.
    bbox_xyxy: tuple[UnitValue, UnitValue, UnitValue, UnitValue] = Field(strict=False)
    detector_score: UnitValue
    model_version: ModelRevision

    @model_validator(mode="after")
    def validate_box(self):
        x_min, y_min, x_max, y_max = self.bbox_xyxy
        if x_min >= x_max or y_min >= y_max:
            raise ValueError("A region must have a positive width and height.")
        return self


class SemanticObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    region_index: RegionIndex | None
    vehicle_part: Label
    damage_type: Label
    visible_severity: Literal["minor", "moderate", "severe", "unknown"]
    strategy: Literal["targeted_crop", "full_image"]
    model_version: ModelRevision


class VisionResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1]
    run_id: VisionId
    attachment_id: VisionId
    image_sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")] | None = Field(
        default=None, exclude_if=lambda value: value is None,
    )
    profile: Literal["fixture", "replay", "live"]
    status: Literal[
        "ok", "low_quality", "no_detection", "timeout", "model_unavailable", "extraction_failed",
    ]
    width: Dimension | None
    height: Dimension | None
    quality_reasons: Annotated[list[Label], Field(max_length=12)]
    detections: Annotated[list[DamageRegion], Field(max_length=24)]
    semantic_observations: Annotated[list[SemanticObservation], Field(max_length=24)]
    elapsed_ms: Annotated[float, Field(ge=0, le=300_000, allow_inf_nan=False)] | None

    @model_validator(mode="after")
    def validate_references(self):
        region_ids = {region.region_index for region in self.detections}
        if len(region_ids) != len(self.detections):
            raise ValueError("Region indices must be unique.")
        if (self.width is None) != (self.height is None) or (
            self.status == "ok" and self.width is None
        ):
            raise ValueError("Successful observations require original image dimensions.")
        targets = set()
        for item in self.semantic_observations:
            if item.region_index is not None and item.region_index not in region_ids:
                raise ValueError("A semantic observation references an unknown region.")
            if item.strategy == "targeted_crop" and item.region_index is None:
                raise ValueError("A targeted crop must reference a detector region.")
            if item.strategy == "targeted_crop":
                if item.region_index in targets:
                    raise ValueError("A region must have at most one targeted observation.")
                targets.add(item.region_index)
        return self


def vision_evidence(result: VisionResult, *, attachment_id: str | None = None) -> Evidence:
    regions = {region.region_index: region for region in result.detections}
    parts: set[tuple[str, str]] = set()
    disagreements: set[int] = set()
    if result.status == "ok":
        for observation in result.semantic_observations:
            if observation.strategy != "targeted_crop" or observation.region_index is None:
                continue
            region = regions[observation.region_index]
            if region.damage_type != observation.damage_type:
                disagreements.add(observation.region_index)
                continue
            tokens = observation.vehicle_part.split("_")
            side = set(tokens) & {"left", "right"}
            if len(side) == 1 and tokens[-1] in {"door", "fender", "bumper"}:
                parts.add((tokens[-1], next(iter(side))))
    attributes = result.model_dump(mode="json")
    attributes.update({
        "evidence_kind": "observation",
        "verification_status": "supplied_vision_result",
        "observed_damage_parts": [] if disagreements else [list(part) for part in sorted(parts)],
        "disagreed_regions": sorted(disagreements),
    })
    return Evidence(
        "ev-supplied-vision", "image", attachment_id or result.attachment_id,
        f"The supplied vision analysis returned {result.status}.", attributes,
        confidence=max((region.detector_score for region in result.detections), default=0.0),
    )
