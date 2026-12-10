"""Fetch benchmark inputs into the repository's ignored data/raw directory."""
import concurrent.futures
import hashlib
import json
import subprocess
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data/raw/vision"
HF = "https://huggingface.co/abdullahg7/AUTOPS-yolo_models"
ML2 = "Phuong6fois7/automatic-car-damage-detection-ml2"
XC = "DileepreddeS/XCarDamage"


def fetch(item):
    name, url, expected = item
    target = CACHE / name
    target.parent.mkdir(parents=True, exist_ok=True)
    row = {"file": name, "source": url}
    try:
        if not target.exists():
            tmp = target.with_suffix(target.suffix + ".partial")
            subprocess.run(["curl.exe", "-fLsS", "--retry", "2", "--connect-timeout", "20",
                            "-o", str(tmp), url], check=True)
            tmp.replace(target)
        with target.open("rb") as stream:
            row.update(bytes=target.stat().st_size, sha256=hashlib.file_digest(stream, "sha256").hexdigest())
        if expected and row["sha256"] != expected:
            row["error"] = "file differs from the frozen benchmark checksum"
    except (OSError, subprocess.SubprocessError) as error:
        row["error"] = str(error)
    print(name, row.get("bytes", row.get("error")), flush=True)
    return row


def main():
    assets = {}
    manifest = json.loads(Path(__file__).with_name("manifest.json").read_text())
    sources = {m["name"]: m["source"] for m in manifest["models"]}
    hashes = {("ml2.zip" if m["name"]=="ml2" else m["name"]+".pt"): m["sha256"] for m in manifest["models"]}
    hashes.update({"notebooks/"+n["file"]: n["sha256"] for n in manifest["notebooks"]})
    for repo, files in [(ML2, {"ml2.zip": "models/best (1).zip", "ml2_classes.json": "configs/class_to_id.json",
                              "ml2_summary.json": "results/evaluation_summary.json"}),
                         (XC, {"xcar.pt": "backend/best.pt"})]:
        rev = sources["ml2" if repo==ML2 else "xcar"].split("/")[5]
        if repo == ML2:
            for notebook in manifest["notebooks"]:
                path = "notebooks/" + notebook["file"]
                files[path] = path
        for name, path in files.items():
            assets[name] = f"https://raw.githubusercontent.com/{repo}/{rev}/{quote(path)}"
    rev = sources["autops8"].split("/resolve/")[1].split("/")[0]
    for name, folder in zip(("autops8", "autops11", "autops26"), ("V2.8.0.196", "V2.8.4.226", "V3.0.8.4.226")):
        assets[name + ".pt"] = f"{HF}/resolve/{rev}/{folder}/best.pt"
    assets["autops.md"] = f"{HF}/raw/{rev}/README.md"
    assets["yolov8s-worldv2.pt"] = "https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8s-worldv2.pt"
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(fetch, ((n,u,hashes.get(n)) for n,u in assets.items())))
    (CACHE / "downloads.json").write_text(json.dumps(rows, indent=2))
    if any("error" in row for row in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
