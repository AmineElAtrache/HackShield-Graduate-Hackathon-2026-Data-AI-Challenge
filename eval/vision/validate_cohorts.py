"""Audit the fixed development/protected cohorts without changing labels or detector outputs."""

import json
from pathlib import Path
import tempfile
import sys

import imagehash
from PIL import Image, ImageFilter
from sklearn.metrics import balanced_accuracy_score, f1_score, multilabel_confusion_matrix
from sklearn.preprocessing import MultiLabelBinarizer

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from src.vericlaim.specialists.vision.observations import load_photo

BASE = ROOT / "data/raw/vision"
PREP = BASE / "prepared"
OUT = Path(__file__).with_name("results")


def read(path):
    return json.loads(path.read_text())


def perceptual_check(splits):
    hashes = {}
    for split, truth in splits.items():
        hashes[split] = {}
        for record in truth["images"]:
            with Image.open(PREP / record["file_name"]) as photo:
                hashes[split][record["id"]] = imagehash.phash(photo, hash_size=8)
    pairs = sorted(
        (int(a - b), i, j)
        for i, a in hashes["development"].items()
        for j, b in hashes["protected"].items()
    )
    return {
        "algorithm": "ImageHash phash, 64 bits",
        "hamming_threshold": 8,
        "pairs": len(pairs),
        "minimum_distance": pairs[0][0],
        "candidates": [
            {"distance": d, "development": i, "protected": j} for d, i, j in pairs if d <= 8
        ],
    }


def cross_check(expected, predicted, reference):
    encoder = MultiLabelBinarizer().fit(expected + predicted)
    y, pred = encoder.transform(expected), encoder.transform(predicted)
    matrices = multilabel_confusion_matrix(y, pred).sum(axis=0)
    scores = {
        "tp": int(matrices[1, 1]),
        "fp": int(matrices[0, 1]),
        "fn": int(matrices[1, 0]),
        "micro_f1": float(f1_score(y, pred, average="micro", zero_division=0)),
    }
    for key in scores:
        assert abs(scores[key] - reference[key]) < 1e-10, (key, scores, reference)
    return scores


def classification(splits):
    scores = {}
    dev_refs = {r["model"]: r for r in read(OUT / "dml/detector-semantics.json")}
    for split, truth in splits.items():
        runs = BASE / "runs" / (split + "-dml")
        for model in dev_refs if split == "development" else ["ml2"]:
            predictions = read(runs / model / "predictions.json")
            actual = []
            found = []
            for item in truth["images"]:
                actual.append(
                    {a["category_id"] for a in truth["annotations"] if a["image_id"] == item["id"]}
                )
                found.append(
                    {
                        a["category_id"]
                        for a in predictions
                        if a["image_id"] == item["id"] and a["score"] >= 0.25
                    }
                )
            for n in [12, 100] if split == "development" else [100]:
                ref = (
                    dev_refs[model]["image_labels_" + str(n)]
                    if split == "development"
                    else read(OUT / "dml/protected-ml2-semantics.json")
                )
                scores[f"{split}-{model}-{n}"] = cross_check(actual[:n], found[:n], ref)
        for mode in ("full", "crops"):
            rows = [
                json.loads(line)
                for line in (runs / "qwen" / (mode + ".jsonl")).read_text().splitlines()
            ]
            prefix = "protected-" if split == "protected" else ""
            ref = read(OUT / (prefix + "qwen-" + mode + ".json"))
            scores[f"{split}-qwen-{mode}"] = cross_check(
                [r["expected"] for r in rows],
                [r.get("predicted", []) for r in rows],
                dict(ref["image_label_counts"], micro_f1=ref["micro_f1"]),
            )
    return scores


def calibration(dev):
    # Every fifth development image, starting at ID 1, reviewed visually before threshold scoring.
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "variant.png"
        for index, row in enumerate(dev["images"][::5]):
            original, stats, _ = load_photo(PREP / row["file_name"])
            group = "fit" if index % 2 == 0 else "check"
            rows.append((group, "original", stats))
            original.thumbnail((640, 640))
            for kind, im in [
                ("blur", original.filter(ImageFilter.GaussianBlur(radius=16))),
                ("dark", original.point(lambda x: x // 32)),
                ("bright", original.point(lambda x: 248 + x // 40)),
            ]:
                im.save(path)
                rows.append((group, kind, load_photo(path)[1]))
    report = {}
    for task, targets, grid in [
        ("blur", {"blur"}, [2.0, 1.0, 4.0, 8.0, 16.0]),
        ("clipping", {"dark", "bright"}, [0.98, 0.90, 0.95, 0.99]),
    ]:

        def accuracy(group, threshold):
            subset = [
                (kind, s) for g, kind, s in rows if g == group and kind in targets | {"original"}
            ]
            values = [
                s["laplacian_variance"] < threshold
                if task == "blur"
                else max(s["dark_fraction"], s["bright_fraction"]) > threshold
                for _, s in subset
            ]
            return float(balanced_accuracy_score([kind in targets for kind, _ in subset], values))

        best = max(grid, key=lambda t: accuracy("fit", t))
        report[task] = {
            "fit_scores": {str(t): accuracy("fit", t) for t in grid},
            "selected": best,
            "check_balanced_accuracy": accuracy("check", best),
            "frozen_threshold": grid[0],
            "frozen_check_balanced_accuracy": accuracy("check", grid[0]),
        }
    return report


if __name__ == "__main__":
    splits = {s: read(PREP / (s + ".json")) for s in ("development", "protected")}
    result = {
        "perceptual_hash": perceptual_check(splits),
        "classification": classification(splits),
        "quality": calibration(splits["development"]),
    }
    (OUT / "integration-validation.json").write_text(json.dumps(result, indent=2))
    print(result["perceptual_hash"], result["quality"])
