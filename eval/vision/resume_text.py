"""Recover a stalled local Ollama text-model pull using its completed byte ranges."""
import hashlib
import json
import os

import requests

from large_assets import BASE, ranged


def matches(path, digest):
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == digest


def seed_ranges(blob, staging, size):
    partial = blob.with_name(blob.name + "-partial")
    if not partial.exists():
        return
    ranges = []
    for path in blob.parent.glob(partial.name + "-*"):
        try:
            row = json.loads(path.read_text())
            start, length = row["Offset"], row["Completed"]
            if 0 <= start <= start + length <= size and 0 < length <= row["Size"]:
                ranges.append((start, start + length))
        except (OSError, ValueError, KeyError):
            continue
    folder = staging.with_name(staging.name + ".parts")
    folder.mkdir(parents=True, exist_ok=True)
    block = 8 * 1024**2
    with partial.open("rb") as source:
        for index, start in enumerate(range(0, size, block)):
            path = folder / str(index)
            offset = start + (path.stat().st_size if path.exists() else 0)
            for left, right in sorted(ranges):
                if left <= offset < min(right, start + block, size):
                    source.seek(offset)
                    chunk = source.read(min(right, start + block, size) - offset)
                    with path.open("ab") as dest:
                        dest.write(chunk)
                    offset += len(chunk)


def main():
    registry = "https://registry.ollama.ai/v2/library/qwen3.5"
    response = requests.get(registry + "/manifests/4b", timeout=30)
    response.raise_for_status()
    manifest = response.json()
    store = BASE / "ollama-models"
    for layer in [*manifest["layers"], manifest["config"]]:
        algo, digest = layer["digest"].split(":")
        if algo != "sha256" or len(bytes.fromhex(digest)) != 32:
            raise ValueError("unsupported registry digest")
        blob = store / "blobs" / ("sha256-" + digest)
        if matches(blob, digest):
            continue
        staging = BASE / "text-recovery" / blob.name
        url = registry + "/blobs/" + layer["digest"]
        if layer["size"] < 1024**2:
            small = requests.get(url, timeout=30)
            small.raise_for_status()
            if hashlib.sha256(small.content).hexdigest() != digest:
                raise ValueError("registry metadata checksum mismatch")
            staging.parent.mkdir(parents=True, exist_ok=True)
            staging.write_bytes(small.content)
        else:
            seed_ranges(blob, staging, layer["size"])
            ranged(url, staging, digest)
        try:
            os.link(staging, blob)
        except FileExistsError:
            if not matches(blob, digest):
                raise ValueError("existing Ollama blob has a different hash")
        staging.unlink()
    target = store / "manifests/registry.ollama.ai/library/qwen3.5/4b"
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name("4b.recovery")
    temp.write_bytes(response.content)
    temp.replace(target)
    print("Verified qwen3.5:4b", hashlib.sha256(response.content).hexdigest())


if __name__ == "__main__":
    main()
