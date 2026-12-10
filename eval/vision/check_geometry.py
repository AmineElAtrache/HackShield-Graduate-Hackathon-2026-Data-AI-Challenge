"""Exercise EXIF orientation, the detector's letterbox transform and normalized display boxes."""

import json
from pathlib import Path
import tempfile
import sys
import numpy as np
from PIL import Image, ImageDraw
import torch
from ultralytics.data.augment import LetterBox
from ultralytics.engine.results import Boxes
from ultralytics.utils.ops import scale_boxes

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from src.vericlaim.specialists.vision.observations import load_photo


def main():
    width, height = 373, 241
    left, top, right, bottom = 48, 37, 163, 111
    expected = [
        (left, top, right, bottom),
        (width - right, top, width - left, bottom),
        (width - right, height - bottom, width - left, height - top),
        (left, height - bottom, right, height - top),
        (top, left, bottom, right),
        (height - bottom, left, height - top, right),
        (height - bottom, width - right, height - top, width - left),
        (top, width - right, bottom, width - left),
    ]
    image = Image.new("RGB", (width, height), "black")
    ImageDraw.Draw(image).rectangle((left, top, right - 1, bottom - 1), fill="red")
    errors = {}
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "geometry.jpg"
        for orientation, target in enumerate(expected, 1):
            exif = Image.Exif()
            exif[274] = orientation
            image.save(path, quality=100, subsampling=0, exif=exif)
            oriented = load_photo(path)[0]
            orig = np.array(oriented)
            padded = LetterBox((640, 640), auto=False)(image=orig)
            yy, xx = np.where((padded[:, :, 0] > 200) & (padded[:, :, 1] < 40))
            box = torch.tensor(
                [[xx.min(), yy.min(), xx.max() + 1, yy.max() + 1]], dtype=torch.float32
            )
            pixels = scale_boxes(padded.shape[:2], box, orig.shape[:2])
            norm = Boxes(
                torch.cat([pixels, torch.ones((1, 2))], dim=1), orig.shape[:2]
            ).xyxyn.numpy()[0]
            assert ((norm >= 0) & (norm <= 1)).all()
            displayed = norm * np.array([oriented.width, oriented.height] * 2)
            errors[orientation] = float(np.max(np.abs(displayed - target)))
    assert max(errors.values()) <= 2, errors
    result = {
        "orientations": 8,
        "input_size": [width, height],
        "detector_size": 640,
        "tolerance_pixels": 2,
        "maximum_coordinate_error_pixels": errors,
    }
    (Path(__file__).with_name("results") / "geometry-roundtrip.json").write_text(
        json.dumps(result, indent=2)
    )
    print(errors)


if __name__ == "__main__":
    main()
