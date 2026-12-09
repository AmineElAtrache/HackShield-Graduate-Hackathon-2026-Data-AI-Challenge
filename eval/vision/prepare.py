"""Prepare disjoint development and evaluation samples from VehiDE validation."""
import argparse
import hashlib
import io
import json
import random
import re
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image

BASE = Path(__file__).resolve().parents[2] / "data/raw/vision"
LABELS = {"mop_lom": "dent", "tray_son": "paint_scratch", "rach": "tear",
          "mat_bo_phan": "missing_part", "be_den": "broken_lamp",
          "thung": "puncture", "vo_kinh": "broken_glass"}
CLASSES = sorted(LABELS.values())


def group(name):
    # Conservative capture-session proxy; the archive has no vehicle identifiers.
    return re.split(r"image\d+\.", Path(name).name.lower())[0]


def prepare(archive, count, seed):
    output = BASE / "prepared"
    output.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as source:
        train, val = [json.loads(source.read(f"0{s}_via_annos.json")) for s in ("Train", "Val")]
        members = {Path(p).name: p for p in source.namelist() if p.lower().endswith((".jpg", ".jpeg", ".png"))}
        train_groups = {group(k) for k in train}
        groups = defaultdict(list)
        for name in sorted(val):
            if name not in train:
                groups[group(name)].append(name)
        keys = sorted(groups)
        random.Random(seed).shuffle(keys)
        stats = {split: {"images": len(rows), "zero_region_images": sum(not r["regions"] for r in rows.values()),
                         "instances": dict(Counter(v["class"] for r in rows.values() for v in r["regions"]))}
                 for split, rows in [("train", train), ("validation", val)]}
        stats["validation_groups_also_in_train"] = len(set(groups) & train_groups)
        stats["seed"] = seed
        seen = set()
        for split, pool in [("development", keys[::2]), ("protected", keys[1::2])]:
            images, annotations = [], []
            skipped = Counter()
            shape = []
            for key in pool:
                if len(images) == count:
                    break
                if key in train_groups:
                    skipped["group_in_train"] += 1
                    continue
                name = groups[key][0]
                if name not in members:
                    continue
                blob = source.read(members[name])
                digest = hashlib.sha256(blob).hexdigest()
                if digest in seen:
                    continue
                try:
                    with Image.open(io.BytesIO(blob)) as img:
                        w, h = img.size
                        if img.getexif().get(274, 1) != 1:
                            skipped["exif_orientation"] += 1
                            continue
                        img.load()
                except OSError:
                    skipped["decode_error"] += 1
                    continue
                pending = []
                for region in val[name]["regions"]:
                    xs, ys = region["all_x"], region["all_y"]
                    if len(xs) != len(ys) or len(xs) < 3 or region["class"] not in LABELS:
                        break
                    points = [(max(0,min(w,float(x))),max(0,min(h,float(y)))) for x,y in zip(xs,ys)]
                    area = abs(sum(x*v-u*y for (x,y),(u,v) in zip(points,points[1:]+points[:1])))/2
                    if area <= 0:
                        break
                    x, y = zip(*points)
                    pending.append({"category_id": CLASSES.index(LABELS[region["class"]])+1,
                                    "bbox":[min(x),min(y),max(x)-min(x),max(y)-min(y)],
                                    "segmentation":[[v for pair in points for v in pair]], "area":area,"iscrowd":0})
                else:
                    seen.add(digest)
                    image_id = len(images)+1
                    dest = output / split / (digest+Path(name).suffix.lower())
                    dest.parent.mkdir(exist_ok=True)
                    dest.write_bytes(blob)
                    images.append({"id":image_id,"file_name":str(dest.relative_to(output).as_posix()),
                                   "width":w,"height":h,"sha256":digest,"capture_group":key,
                                   "group_in_train":key in train_groups})
                    shape.append([w,h])
                    for ann in pending:
                        annotations.append(dict(ann,id=len(annotations)+1,image_id=image_id))
                    continue
                skipped["invalid_annotation"] += 1
            data = {"images":images,"annotations":annotations,
                    "categories":[{"id":i+1,"name":c} for i,c in enumerate(CLASSES)]}
            manifest = output / (split+".json")
            manifest.write_text(json.dumps(data))
            stats[split] = {"images":len(images),"classes":dict(Counter(CLASSES[a["category_id"]-1] for a in annotations)),
                            "skipped":dict(skipped), "dimension_range": [list(map(min,zip(*shape))),list(map(max,zip(*shape)))] if shape else []}
            stats[split]["manifest_sha256"] = hashlib.sha256(manifest.read_bytes()).hexdigest()
        (output/"dataset.json").write_text(json.dumps(stats,indent=2))
        print(json.dumps(stats,indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path, default=BASE/"vehide.zip")
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--seed", type=int, default=20261209)
    args = parser.parse_args()
    prepare(args.archive,args.count,args.seed)
