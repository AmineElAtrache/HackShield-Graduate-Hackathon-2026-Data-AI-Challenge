"""Compare full-frame and region-conditioned Qwen on the same development photos."""
import argparse
import hashlib
import json
import sys
import time
import urllib.request
from pathlib import Path
from prepare import BASE, CLASSES

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from src.vericlaim.specialists.vision.observations import load_photo,observe


def main(detector, limit, port, backend, split):
    truth=json.loads((BASE/"prepared"/(split+".json")).read_text())
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/tags",timeout=8) as r:
        models=json.load(r)["models"]
    revision=next(m["digest"] for m in models if m["name"]=="qwen3-vl:4b")
    runs=BASE/"runs"/(split if backend=="cuda" else split+"-"+backend)
    predictions=json.loads((runs/detector/"predictions.json").read_text()) if detector else []
    folder=runs/"qwen"
    folder.mkdir(exist_ok=True,parents=True)
    modes=["full","crops"] if detector else ["full"]
    for mode in modes:
        rows=[]
        for im in truth["images"][:limit]:
            expected={CLASSES[a["category_id"]-1] for a in truth["annotations"] if a["image_id"]==im["id"]}
            detections=sorted((p for p in predictions if p["image_id"]==im["id"] and p["score"]>=.25),
                              key=lambda p:-p["score"])
            boxes=[]
            if mode=="crops":
                for i,p in enumerate(detections[:2]):
                    x,y,w,h=p["bbox"]
                    coords=[x/im["width"],y/im["height"],(x+w)/im["width"],(y+h)/im["height"]]
                    boxes.append({"region_id":f"region-{i}","bbox_xyxy":[max(0,min(1,t)) for t in coords]})
            row={"id":im["id"],"sha256":im["sha256"],"expected":sorted(expected),"mode":mode}
            started=time.perf_counter()
            try:
                image,quality,reasons=load_photo(BASE/"prepared"/im["file_name"])
                response=observe(image,boxes,im["sha256"],revision,port=port)
                labels={o["damage"] for o in response["observations"] if not o["uncertain"] and o["damage"]!="unknown"}
                row.update(result=response,quality_flags=reasons,predicted=sorted(labels),
                           tp=len(labels & expected),fp=len(labels-expected),fn=len(expected-labels))
            except Exception as exc:
                row.update(error=str(exc)[:300],tp=0,fp=0,fn=len(expected))
            row["elapsed_ms"]=1000*(time.perf_counter()-started)
            rows.append(row)
            (folder/f"{mode}.jsonl").write_text("\n".join(map(json.dumps,rows)))
        counts={k:sum(r[k] for r in rows) for k in ("tp","fp","fn")}
        t,p,n=counts.values()
        report={"mode":mode,"detector":detector,"split":split,"model_digest":revision,"attempted":len(rows),
                "errors":sum("error" in r for r in rows),"image_label_counts":counts,
                "micro_f1":2*t/(2*t+p+n) if 2*t+p+n else None,
                "full_frame_fallbacks":sum(r.get("result",{}).get("strategy")=="full_only" for r in rows) if mode=="crops" else 0}
        import numpy as np
        report["elapsed_ms"]={f"p{q}":float(np.percentile([r["elapsed_ms"] for r in rows],q)) for q in (50,95)}
        report["adapter_sha256"]=hashlib.sha256(Path(sys.modules[observe.__module__].__file__).read_bytes()).hexdigest()
        out=Path(__file__).with_name("results")
        out.mkdir(exist_ok=True)
        prefix="" if split=="development" else split+"-"
        (out/f"{prefix}qwen-{mode}.json").write_text(json.dumps(report,indent=2))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--detector")
    p.add_argument("--limit",type=int,default=12)
    p.add_argument("--port",type=int,default=11435)
    p.add_argument("--backend",choices=["cuda","cpu","dml"],default="cuda")
    p.add_argument("--split",choices=["development","protected"],default="development")
    args=p.parse_args()
    if args.limit<1:p.error("--limit must be positive")
    main(args.detector,args.limit,args.port,args.backend,args.split)
