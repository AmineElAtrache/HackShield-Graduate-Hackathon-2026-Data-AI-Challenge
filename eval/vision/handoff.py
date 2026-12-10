"""Record local artifact provenance and compare image-level labels on the exact Qwen cohort."""
import hashlib
import json
import platform
import statistics
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

from prepare import BASE
from infer import adapter_configuration


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def image_labels(truth, predictions, limit):
    tp = fp = fn = 0
    for image in truth["images"][:limit]:
        expected = {a["category_id"] for a in truth["annotations"] if a["image_id"] == image["id"]}
        found = {p["category_id"] for p in predictions if p["image_id"] == image["id"] and p["score"] >= .25}
        tp += len(expected & found)
        fp += len(found - expected)
        fn += len(expected - found)
    return {"tp": tp, "fp": fp, "fn": fn, "micro_f1": 2 * tp / (2 * tp + fp + fn)}


def main():
    directory = Path(__file__).resolve().parent
    output = directory / "results"
    truth = read(BASE / "prepared/development.json")
    sources = {i["file"]: i["source"] for i in read(BASE / "downloads.json")}
    hardware = subprocess.check_output(["nvidia-smi", "--query-gpu=name,driver_version,memory.total",
                                        "--format=csv,noheader,nounits"], text=True).splitlines()
    runtime = {"gpus": hardware, "processor": platform.processor(), "platform": platform.platform(),
               "python": sys.version.split()[0], "packages": {k: version(k) for k in (
                   "torch", "torchvision", "ultralytics", "opencv-python-headless", "pycocotools",
                   "onnx", "onnxruntime-directml", "pillow", "numpy")}}
    models = []
    measurements = []
    for path in sorted((output / "dml").glob("development-*.json")):
        result = read(path)
        name = result["model"]
        run = BASE / "runs/development-dml" / name
        rows = [json.loads(line) for line in (run / "images.jsonl").read_text().splitlines()]
        images = [row for row in rows if row["id"] > 0]
        predictions = read(run / "predictions.json")
        measurements.append({"model": name, "p50_ms": statistics.median(r["elapsed_ms"] for r in images),
                             "quality_flagged": sum(bool(r["quality_flags"]) for r in images),
                             "image_labels_12": image_labels(truth, predictions, 12),
                             "image_labels_100": image_labels(truth, predictions, 100)})
        sha = result["sha256"]
        filename = "ml2.zip" if name == "ml2" else name + ".pt"
        models.append({"name": name, "source": sources[filename], "sha256": sha,
                       "onnx_sha256": digest(BASE / "onnx" / (sha + "-640.onnx"))})
    notebooks = [{"file": p.name, "source": sources["notebooks/" + p.name], "sha256": digest(p)}
                 for p in sorted((BASE / "notebooks").glob("*.ipynb"))]
    manifest = {"measured_host": runtime, "selected": "ml2", "license_notes": "README.md",
                "models": models, "notebooks": notebooks, "dataset": {
                    "source": "https://www.kaggle.com/datasets/hendrichscullen/vehide-dataset-automatic-vehicle-damage-detection",
                    "split": "results/frozen-split.json", "sample_sha256": digest(BASE / "sample.zip")},
                "controls": read(BASE / "control-manifest.json"),
                "qwen": {"tag": "qwen3-vl:4b", "quantization": "Q4_K_M", "runtime": "Ollama Vulkan",
                         "digest": read(output / "qwen-full.json")["model_digest"]}}
    manifest["demo_configuration"] = adapter_configuration("dml", True, manifest["qwen"]["digest"])
    manifest["demo_photo_sha256"] = "04cbf035c5dcd7e1f9cead14e45945bb6b93a4372a4b2013a2518dcd6094ad56"
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2))
    (output / "dml/detector-semantics.json").write_text(json.dumps(measurements, indent=2))
    protected = BASE / "runs/protected-dml/ml2"
    protected_labels = image_labels(read(BASE / "prepared/protected.json"), read(protected / "predictions.json"), 100)
    (output / "dml/protected-ml2-semantics.json").write_text(json.dumps(protected_labels, indent=2))


if __name__ == "__main__":
    main()
