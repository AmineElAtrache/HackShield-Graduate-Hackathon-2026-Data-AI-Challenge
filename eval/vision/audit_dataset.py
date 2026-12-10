"""Audit original annotations and decode complete images available in a ZIP prefix."""
import csv
import hashlib
import io
import json
import statistics
import struct
import time
import zlib
from collections import Counter
from pathlib import Path
from PIL import Image,ImageOps
from prepare import BASE


def members(path):
    with path.open("rb") as f:
        while True:
            data=f.read(30)
            if len(data)!=30 or data[:4]!=b"PK\x03\x04":
                return
            header=struct.unpack("<IHHHHHIIIHH",data)
            name=f.read(header[-2]).decode()
            extra=f.read(header[-1])
            if header[2]&8: raise ValueError("streamed ZIP descriptors unsupported")
            size=struct.unpack_from("<Q",extra,12)[0] if header[7]==0xffffffff else header[7]
            blob=f.read(size)
            if len(blob)!=size:
                return
            decoded=zlib.decompress(blob,-15) if header[3]==8 else blob
            if zlib.crc32(decoded)!=header[6]: raise ValueError("bad member CRC")
            yield name,decoded


def main():
    rows=[]
    counts={}
    decode_errors=[]
    for name,blob in members(BASE/"vehide.zip"):
        if name.endswith(".json"):
            annotations=json.loads(blob)
            counts[name]={"sha256":hashlib.sha256(blob).hexdigest(),"images":len(annotations),
                          "empty_images":sum(not r["regions"] for r in annotations.values()),
                          "instances":dict(Counter(region["class"] for im in annotations.values() for region in im["regions"]))}
        elif name.lower().endswith((".jpg",".jpeg",".png")):
            start=time.perf_counter()
            try:
                with Image.open(io.BytesIO(blob)) as img:
                    w,h=img.size
                    rgb=ImageOps.exif_transpose(img).convert("RGB")
                    rgb.thumbnail((640,640))
            except OSError as exc:
                decode_errors.append({"image":name,"error":str(exc)})
                continue
            rows.append({"width":w,"height":h,"decode_orient_resize_ms":1000*(time.perf_counter()-start)})
    if not rows: raise ValueError("No complete photographs")
    timings=sorted(r["decode_orient_resize_ms"] for r in rows)
    audit={"annotations":counts,"decode_errors":decode_errors,"local_preprocessing":{"selection":"complete JPEGs in archive transfer prefix, archive order",
        "images":len(rows),"width_range":[min(r['width'] for r in rows),max(r['width'] for r in rows)],
        "height_range":[min(r['height'] for r in rows),max(r['height'] for r in rows)],
        "mean_ms":statistics.mean(timings),"p95_ms":timings[(95*len(rows)+99)//100-1],
        "operation":"Pillow decode, orient, convert RGB and thumbnail 640; CPU only; excludes archive I/O"}}
    out=Path(__file__).with_name("results")
    out.mkdir(exist_ok=True)
    (out/"dataset-audit.json").write_text(json.dumps(audit,indent=2))
    print(json.dumps(audit["local_preprocessing"]))


if __name__=="__main__":main()
