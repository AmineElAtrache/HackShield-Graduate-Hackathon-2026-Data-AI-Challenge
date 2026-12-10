"""Prewarm one local Ollama model and record batch-one cold and warm timings."""
import argparse
import json
import subprocess
import threading
import time
import urllib.request
from pathlib import Path


def api(endpoint, body=None):
    raw = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request("http://127.0.0.1:11435/api/" + endpoint, data=raw,
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=180) as response:
        return json.load(response)


def measure(tag, keep_alive):
    revision = next(m["digest"] for m in api("tags")["models"] if m["name"] == tag)
    api("generate", {"model": tag, "keep_alive": 0, "stream": False})
    for _ in range(60):
        if all(m["name"] != tag for m in api("ps")["models"]):
            break
        time.sleep(1)
    else:
        raise RuntimeError("model did not unload before cold measurement")
    samples = []
    stop = threading.Event()

    def sample():
        while not stop.is_set():
            reading = subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used",
                                               "--format=csv,noheader,nounits"], text=True)
            samples.append(int(reading.splitlines()[0]))
            stop.wait(.5)

    monitor = threading.Thread(target=sample, daemon=True)
    monitor.start()
    results = []
    try:
        for phase in ("cold", "warm"):
            start = time.perf_counter()
            prompt = ("<|im_start|>user\nReturn JSON with status ready.<|im_end|>\n"
                      "<|im_start|>assistant\n<think>\n\n</think>\n\n")
            schema = {"type":"object","properties":{"status":{"type":"string","enum":["ready"]}},"required":["status"]}
            response = api("generate", {"model": tag, "prompt": prompt, "raw": True, "format": schema,
                           "options": {"num_predict": 128, "num_ctx": 8192, "temperature": 0},
                           "stream": False, "keep_alive": keep_alive})
            results.append({"phase": phase, "wall_s": time.perf_counter()-start,
                            "load_s": response["load_duration"]/1e9, "tokens": response["eval_count"],
                            "done_reason": response.get("done_reason"),
                            "answered": json.loads(response["response"]) == {"status":"ready"}})
        resident = next(m for m in api("ps")["models"] if m["name"] == tag)
    finally:
        stop.set()
        monitor.join()
    record = {"model": tag, "digest": revision, "probe": "one short text request, batch one", "runs": results,
              "resident_vram_bytes": resident["size_vram"], "peak_sampled_nvidia_device_mib": max(samples),
              "keep_alive": keep_alive}
    target = Path(__file__).with_name("results") / ("runtime-" + tag.replace(":","-") + ".json")
    target.write_text(json.dumps(record, indent=2))
    print(tag, results, record["peak_sampled_nvidia_device_mib"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("model", choices=["qwen3-vl:4b","qwen3.5:4b"])
    parser.add_argument("--keep-alive", default="10m")
    args = parser.parse_args()
    measure(args.model, args.keep_alive)
