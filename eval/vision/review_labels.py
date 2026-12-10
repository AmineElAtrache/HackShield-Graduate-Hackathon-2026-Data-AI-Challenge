"""Prepare private protected-label overlays and a blank checklist for the joint review."""
import json
from pathlib import Path
from PIL import Image, ImageDraw

BASE = Path(__file__).resolve().parents[2] / "data/raw/vision/prepared"
OUTPUT = BASE.parents[1] / "mvp-integration/label-review"


def main():
    truth = json.loads((BASE / "protected.json").read_text())
    labels = {c["id"]: c["name"] for c in truth["categories"]}
    OUTPUT.mkdir(parents=True, exist_ok=True)
    records = []
    for image in truth["images"]:
        with Image.open(BASE / image["file_name"]) as photo:
            frame = photo.convert("RGB")
        draw = ImageDraw.Draw(frame)
        ids = []
        for annotation in truth["annotations"]:
            if annotation["image_id"] != image["id"]:
                continue
            ids.append(annotation["id"])
            for polygon in annotation["segmentation"]:
                points = list(zip(polygon[::2], polygon[1::2]))
                draw.line(points + [points[0]], fill="yellow", width=3)
                draw.text(points[0], f"{annotation['id']} {labels[annotation['category_id']]}",
                          fill="white", stroke_width=2, stroke_fill="black")
        name = f"{image['id']:03d}.jpg"
        frame.save(OUTPUT / name, quality=90)
        records.append({"overlay":name,"image_sha256":image["sha256"],"annotation_ids":ids,
                        "reviewer":None,"outcome":None,"notes":""})
    review = OUTPUT / "checklist.jsonl"
    if not review.exists():
        review.write_text("\n".join(map(json.dumps, records))+"\n", encoding="utf-8")
    print(len(records), "overlays in", OUTPUT)


if __name__ == "__main__":
    main()
