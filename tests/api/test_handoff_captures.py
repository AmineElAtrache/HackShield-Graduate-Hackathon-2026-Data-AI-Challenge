import json
from hashlib import sha256

import pytest
from PIL import Image

from eval.vision import verify_handoff
from src.vericlaim.vision_smoke import prepare_bundle


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    prepare_bundle(tmp_path)
    with Image.open(tmp_path / "photo.webp") as image:
        image.convert("RGB").save(tmp_path / "photo.jpg")
        image.thumbnail((32, 32))
        image.convert("RGB").save(tmp_path / "degraded.jpg")
        small_size = image.size
    live = json.loads((tmp_path / "vision-replay.json").read_bytes())
    small = json.loads((tmp_path / "vision-low-quality.json").read_bytes())
    live["image_sha256"] = sha256((tmp_path / "photo.jpg").read_bytes()).hexdigest()
    small.update(
        profile="live", quality_reasons=["small_image"], width=small_size[0], height=small_size[1],
        image_sha256=sha256((tmp_path / "degraded.jpg").read_bytes()).hexdigest(),
    )
    captures = {
        "live": dict(live, run_id="live-run", profile="live"),
        "replay": live,
        "degraded": small,
    }
    for name, result in captures.items():
        (tmp_path / f"{name}-v1.json").write_text(json.dumps(result), encoding="utf-8")
    manifest = {
        "demo_photo_sha256": live["image_sha256"],
        "selected": "synthetic",
        "models": [{"name": "synthetic", "sha256": "manual-replay-v1"}],
        "qwen": {"digest": "manual-replay-v1"},
    }
    directory = tmp_path / "eval/vision"
    directory.mkdir(parents=True)
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr(verify_handoff, "ROOT", tmp_path)
    return tmp_path


def test_frozen_captures_match_each_other_and_manifest(bundle):
    captures, digest, hashes = verify_handoff.load_captures(bundle, bundle / "photo.jpg")
    assert captures["live"].image_sha256 == captures["replay"].image_sha256 == digest
    assert hashes["degraded.jpg"] == sha256((bundle / "degraded.jpg").read_bytes()).hexdigest()


@pytest.mark.parametrize("change", ["original", "degraded", "observation", "revision"])
def test_frozen_capture_mismatch_is_rejected(bundle, change):
    if change in {"original", "degraded"}:
        filename = "photo.jpg" if change == "original" else "degraded.jpg"
        (bundle / filename).write_bytes(b"different asset")
    else:
        names = ["live", "replay"] if change == "revision" else ["replay"]
        for name in names:
            path = bundle / f"{name}-v1.json"
            capture = json.loads(path.read_bytes())
            if change == "revision":
                capture["detections"][0]["model_version"] = "other-checkpoint"
            else:
                capture["semantic_observations"][0]["vehicle_part"] = "bumper"
            path.write_text(json.dumps(capture), encoding="utf-8")
    with pytest.raises(ValueError):
        verify_handoff.load_captures(bundle, bundle / "photo.jpg")
