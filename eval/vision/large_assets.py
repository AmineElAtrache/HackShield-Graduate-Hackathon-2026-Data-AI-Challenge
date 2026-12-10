"""Resume large public downloads in verified ranges (Windows, requests and curl)."""
import concurrent.futures
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path
import requests

BASE = Path(__file__).resolve().parents[2] / "data/raw/vision"
DATA = "https://www.kaggle.com/api/v1/datasets/download/hendrichscullen/vehide-dataset-automatic-vehicle-damage-detection"
REGISTRY = "https://registry.ollama.ai/v2/library/qwen3-vl"


def verify_dataset(archive):
    with zipfile.ZipFile(archive) as source:
        bad = source.testzip()
        if bad:
            raise ValueError(f"archive member failed CRC: {bad}")
        names = source.namelist()
        if not {"0Train_via_annos.json", "0Val_via_annos.json"} <= set(names):
            raise ValueError("VehiDE annotation files missing")
    with archive.open("rb") as stream:
        fingerprint = hashlib.file_digest(stream, "sha256").hexdigest()
    result = {"sha256": fingerprint, "bytes": archive.stat().st_size, "members": len(names),
              "jpeg_members": sum(n.lower().endswith((".jpg", ".jpeg")) for n in names), "crc_checked": True}
    out = Path(__file__).with_name("results") / "vehide-archive.json"
    out.write_text(json.dumps(result, indent=2))
    print(result, flush=True)


def ranged(url, dest, digest=None):
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and digest:
        with dest.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() == digest:
                return
    with requests.get(url, headers={"Range":"bytes=0-0"}, timeout=30, stream=True) as resp:
        resp.raise_for_status()
        size = int(resp.headers["Content-Range"].split("/")[-1])
        endpoint = resp.url
    cache = dest.with_name(dest.name+".parts")
    cache.mkdir(exist_ok=True)
    block = 8*1024**2

    def part(i):
        begin, end = i*block,min(size,(i+1)*block)-1
        out = cache/str(i)
        if out.exists() and out.stat().st_size == end-begin+1:
            return out
        client = requests.Session()
        for attempt in range(8):
            try:
                offset=out.stat().st_size if out.exists() else 0
                if offset>end-begin+1: raise ValueError("invalid partial chunk length")
                while begin+offset<=end:
                    first=begin+offset
                    last=min(end,first+512*1024-1)
                    with client.get(endpoint,headers={"Range":f"bytes={first}-{last}"},timeout=(12,35),stream=True) as r:
                        if r.status_code != 206 or r.headers.get("Content-Range") != f"bytes {first}-{last}/{size}":
                            raise ValueError(f"range rejected (HTTP {r.status_code})")
                        with out.open("ab") as f:
                            for chunk in r.iter_content(65536):
                                f.write(chunk)
                                offset+=len(chunk)
                if out.stat().st_size != end-begin+1:
                    raise ValueError("short range")
                return out
            except (requests.RequestException, ValueError):
                client.close()
                if attempt==7:
                    raise RuntimeError(f"transfer failed at byte {begin}") from None
                time.sleep(min(8,2**attempt))

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        parts=list(pool.map(part,range((size+block-1)//block)))
    tmp = dest.with_name(dest.name+".assembling")
    with tmp.open("wb") as f:
        for path in parts:
            with path.open("rb") as src:
                shutil.copyfileobj(src,f)
    with tmp.open("rb") as f:
        actual = hashlib.file_digest(f,"sha256").hexdigest()
    if digest and digest!=actual:
        raise ValueError("digest mismatch")
    tmp.replace(dest)
    for path in parts:
        path.unlink()
    cache.rmdir()
    print(dest.name, size, actual,flush=True)


if __name__=="__main__":
    BASE.mkdir(parents=True,exist_ok=True)
    if sys.argv[1]=="dataset":
        archive=BASE/"vehide.full.zip"
        if not archive.exists():
            headers=subprocess.check_output(["curl.exe","-fsS","-D","-","-o","NUL",DATA],text=True)
            url=re.search(r"(?im)^location: (.+)$",headers).group(1).strip()
            ranged(url,archive)
        verify_dataset(archive)
    elif sys.argv[1]=="runtime":
        ranged("https://github.com/ollama/ollama/releases/latest/download/ollama-windows-amd64.zip",BASE/"ollama.full.zip")
    elif sys.argv[1]=="qwen":
        raw=requests.get(REGISTRY+"/manifests/4b",timeout=30)
        raw.raise_for_status()
        model=raw.json()
        for layer in [*model["layers"],model["config"]]:
            digest=layer["digest"]
            path=BASE/"ollama-models/blobs"/digest.replace(":","-")
            ranged(REGISTRY+"/blobs/"+digest,path,digest.split(":")[1])
        path=BASE/"ollama-models/manifests/registry.ollama.ai/library/qwen3-vl/4b"
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(raw.content)
