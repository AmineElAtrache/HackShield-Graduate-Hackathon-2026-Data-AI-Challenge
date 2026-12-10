"""Score downloaded detectors once the frozen images and CUDA runtime are ready."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/"data/raw/vision"
OUT=ROOT/"eval/vision/results"
MODELS=["ml2","xcar","autops8","autops11","autops26","yolov8s-worldv2"]


def main(hours):
    deadline=time.monotonic()+hours*3600
    statusfile=BASE/"gpu-benchmark-status.json"
    done=set()
    while True:
        missing=[m for m in ("torch","torchvision","ultralytics","cv2","pycocotools","matplotlib")
                 if importlib.util.find_spec(m) is None]
        labels=BASE/"prepared/development.json"
        ready_images=len(json.loads(labels.read_text())["images"]) if labels.exists() else 0
        ready_weights={m for m in MODELS if (BASE/(m+(".zip" if m=="ml2" else ".pt"))).is_file()}
        state={"measured_or_attempted":sorted(done),"ready_weights":sorted(ready_weights),
               "missing_packages":missing,"development_images":ready_images}
        if not missing and ready_images>=100:
            import torch
            state["cuda_available"]=torch.cuda.is_available()
            if state["cuda_available"]:
                for name in sorted(ready_weights-done):
                    call=subprocess.run([sys.executable,str(ROOT/"eval/vision/run.py"),"--models",name],
                                        cwd=ROOT,timeout=3600)
                    done.add(name)
                    if call.returncode: state["runner_exit_code"]=call.returncode
                if done:
                    subprocess.run([sys.executable,str(ROOT/"eval/vision/report.py")],cwd=ROOT,check=True)
        statusfile.write_text(json.dumps(state,indent=2))
        if len(done)==len(MODELS):return
        if time.monotonic()>deadline: raise SystemExit("Stopped at time limit; see gpu-benchmark-status.json")
        time.sleep(30)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--hours",type=float,default=3)
    main(parser.parse_args().hours)
