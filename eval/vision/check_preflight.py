"""Exercise the vision preflight on controlled variants of one development photo."""
import json
import tempfile
from pathlib import Path

from PIL import Image, ImageFilter

from infer import infer
from prepare import BASE


def main():
    photo = next((BASE / "prepared/development").glob("*.jpg"))
    checks = {}
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        with Image.open(photo) as source:
            source.resize((32, 32)).save(root / "small.jpg")
            source.resize((640, 480)).filter(ImageFilter.GaussianBlur(25)).save(root / "blur.jpg")
        Image.new("RGB", (640, 480), "white").save(root / "clipped.png")
        (root / "corrupt.jpg").write_bytes(b"synthetic unreadable image")
        cases = [(photo, "model_unavailable", None), (root/"small.jpg", "low_quality", "small_image"),
                 (root/"blur.jpg", "low_quality", "blur_candidate"),
                 (root/"clipped.png", "low_quality", "clipped_image"),
                 (root/"corrupt.jpg", "extraction_failed", None)]
        for path, expected, reason in cases:
            result = infer(path, root/"absent.pt", "dml")
            assert result["status"] == expected, (expected, result)
            if reason:
                assert reason in result["quality_reasons"], result
            checks["clean" if path == photo else path.stem] = {
                "status": result["status"], "quality_reasons": result["quality_reasons"],
                "issues": result["issues"]}
    Path(__file__).with_name("results").joinpath("quality-checks.json").write_text(json.dumps(checks, indent=2))


if __name__ == "__main__":
    main()
