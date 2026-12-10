"""Mounim's single-photo evidence handoff. Run from the repository root."""
import argparse
import hashlib
import json
import sys
import time
import uuid
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
DETECTION_OPTIONS = {"imgsz": 640, "conf": .25, "iou": .7, "max_det": 100}


def adapter_configuration(device, use_qwen, semantic_revision=None):
    files = ["eval/vision/infer.py", "eval/vision/detector.py", "eval/vision/run.py",
             "src/vericlaim/specialists/vision/observations.py"]
    if device == "dml":
        files.append("eval/vision/dml.py")
    sources = {f: hashlib.sha256((ROOT / f).read_text(encoding="utf-8").encode()).hexdigest() for f in files}
    return {"device": device, "detector_options": dict(DETECTION_OPTIONS), "sources": sources,
            "semantic_model": "qwen3-vl:4b" if use_qwen else None, "semantic_revision": semantic_revision}


def infer(path, checkpoint, device, use_qwen=False, port=11435):
    from src.vericlaim.specialists.vision.observations import load_photo,observe
    start=time.perf_counter()
    result={"schema_version":1,"run_id":uuid.uuid4().hex,"profile":"live","status":"extraction_failed",
            "width":None,"height":None,"detections":[],"semantic_observations":[],"evidences":[],
            "quality_reasons":[],"timings_ms":{},"issues":[]}
    try:
        if path.stat().st_size>30_000_000:
            raise ValueError("input byte limit")
        with path.open("rb") as stream:
            digest=hashlib.file_digest(stream,"sha256").hexdigest()
        attachment="image-"+digest[:20]
        result.update(attachment_id=attachment,content_sha256=digest)
        image,stats,reasons=load_photo(path)
        result.update(width=image.width,height=image.height,quality=stats,quality_reasons=reasons)
        result["timings_ms"]["preprocessing"]=1000*(time.perf_counter()-start)
        if reasons:
            result["status"]="low_quality"
            return result
        if not checkpoint.is_file():
            result["status"]="model_unavailable"
            result["issues"].append("checkpoint_missing")
            return result
        try:
            from detector import artifact_hash,load_detector
            from run import canonical
            model=load_detector(checkpoint)
            version=artifact_hash(checkpoint)
            if device=="dml":
                from dml import DmlDetector
                model=DmlDetector(model,checkpoint,version)
        except (ImportError,RuntimeError,ValueError,OSError) as exc:
            result["status"]="model_unavailable"
            result["issues"].append(type(exc).__name__)
            return result
        result.update(detector_sha256=version,device=model.device_name if device=="dml" else device)
        tick=time.perf_counter()
        prediction=model.predict(image,device=device,**DETECTION_OPTIONS,
                                 verbose=False,save=False)[0]
        result["timings_ms"]["detection"]=1000*(time.perf_counter()-tick)
        if device=="dml":result["provider_events"]=model.profile()
        for i,box in enumerate(prediction.boxes):
            x,y,u,v=[max(0.,min(1.,t)) for t in box.xyxyn[0].tolist()]
            if not (x<u and y<v):
                raise ValueError("invalid_detector_region")
            native=prediction.names[int(box.cls.item())]
            region=f"region-{i}"
            hit={"region_id":region,"bbox_xyxy":[x,y,u,v],"label":canonical(native) or "unknown",
                 "native_label":native,"confidence":float(box.conf.item()),"model_revision":version}
            result["detections"].append(hit)
            result["evidences"].append({"evidence_id":f"ev-image-{digest[:20]}-r{i}","source_type":"image",
                "source_ref":attachment+"#"+region,"claim":f"Detector reports {native}.",
                "confidence":hit["confidence"],"attributes":{**hit,"verification":"unverified"}})
        result["status"]="ok" if result["detections"] else "no_detection"
        if use_qwen:
            import urllib.request
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/tags",timeout=8) as response:
                    rev=next(m["digest"] for m in json.load(response)["models"] if m["name"]=="qwen3-vl:4b")
                vl=observe(image,result["detections"],attachment,rev,port=port)
                result.update(semantic_observations=vl["observations"],semantic_status="ok",
                              strategy=vl["strategy"],semantic_revision=vl["model_revision"])
                result["evidences"].extend(vl["evidences"])
                result["timings_ms"]["semantics"]=vl["elapsed_ms"]
                region_labels={h["region_id"]:h["label"] for h in result["detections"]}
                for obs in vl["observations"]:
                    label=region_labels.get(obs["region_id"])
                    if label and label!="unknown" and obs["damage"] not in (label,"unknown"):
                        result["issues"].append("detector_vlm_disagreement:"+obs["region_id"])
            except Exception as exc:
                result["semantic_status"]="timeout" if isinstance(exc,TimeoutError) else "extraction_failed"
                result["issues"].append(type(exc).__name__)
    except Exception as exc:
        result["status"]="extraction_failed"
        result["issues"].append(type(exc).__name__)
    finally:
        result["configuration"] = adapter_configuration(device, use_qwen, result.get("semantic_revision"))
        result["timings_ms"]["total"]=1000*(time.perf_counter()-start)
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("photo",type=Path)
    p.add_argument("--checkpoint",type=Path,required=True)
    p.add_argument("--device",default="cuda:0",choices=["cpu","cuda:0","dml"])
    p.add_argument("--qwen",action="store_true")
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    output=infer(a.photo,a.checkpoint,a.device,a.qwen)
    a.output.parent.mkdir(exist_ok=True,parents=True)
    a.output.write_text(json.dumps(output,indent=2))
    print(output["status"],len(output["detections"]),"regions")
