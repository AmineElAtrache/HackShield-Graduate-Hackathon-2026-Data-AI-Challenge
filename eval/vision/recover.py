"""Resume pinned checkpoint or wheel downloads in small independently saved pieces."""
import argparse
import concurrent.futures
import hashlib
import json
import os
import time
from pathlib import Path

import requests
from fetch import CACHE


def retrieve(url, target, size, expected, git_blob=False, headers=None):
    headers = headers or {}
    def digest(path):
        state = hashlib.sha1(f"blob {size}\0".encode()) if git_blob else hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024**2), b""):
                state.update(block)
        return state.hexdigest()
    if target.exists() and digest(target) == expected:
        return
    chunks = target.with_name(target.name + ".chunks")
    chunks.mkdir(parents=True, exist_ok=True)
    step = 128 * 1024
    def part(start):
        last = min(size, start + step) - 1
        path = chunks / str(start)
        for attempt in range(10):
            pos = start + (path.stat().st_size if path.exists() else 0)
            if pos == last + 1:
                return path
            try:
                with requests.get(url, headers={**headers, "Range":f"bytes={pos}-{last}"},
                                  stream=True, timeout=(15,35)) as res:
                    if res.status_code != 206 or res.headers.get("Content-Range") != f"bytes {pos}-{last}/{size}":
                        raise ValueError(f"server declined byte range: HTTP {res.status_code}")
                    with path.open("ab") as out:
                        for block in res.iter_content(8192):
                            out.write(block)
                if path.stat().st_size == last-start+1:
                    return path
            except (requests.RequestException, ValueError):
                time.sleep(min(5,1+attempt))
        raise RuntimeError(f"incomplete range {start} of {target.name}")
    tmp = target.with_suffix(target.suffix+".assembling")
    with concurrent.futures.ThreadPoolExecutor(12) as pool, tmp.open("wb") as stream:
        for path in pool.map(part,range(0,size,step)):
            stream.write(path.read_bytes())
    if tmp.stat().st_size!=size or digest(tmp)!=expected:
        raise ValueError(f"integrity mismatch for {target.name}")
    tmp.replace(target)
    print(target.name, size, expected, flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("asset", choices=["ml2.zip","xcar.pt","onnx","onnxruntime-directml"])
    args=parser.parse_args()
    if args.asset in ("ml2.zip","xcar.pt"):
        manifest=json.loads((CACHE/"downloads.json").read_text())
        meta=json.loads((CACHE/(args.asset+".metadata.json")).read_text())
        url=next(r["source"] for r in manifest if r["file"]==args.asset)
        retrieve(url,CACHE/args.asset,meta["size"],meta["sha"],git_blob=True)
    else:
        ver={"onnx":"1.20.1","onnxruntime-directml":"1.24.4"}[args.asset]
        r=requests.get(f"https://pypi.org/pypi/{args.asset}/{ver}/json",timeout=60)
        r.raise_for_status()
        item=next(f for f in r.json()["urls"] if "cp311" in f["filename"] and f["filename"].endswith("win_amd64.whl"))
        retrieve(item["url"],CACHE/"wheels"/item["filename"],item["size"],item["digests"]["sha256"])
