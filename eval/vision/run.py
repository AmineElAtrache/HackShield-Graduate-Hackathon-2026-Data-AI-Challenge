"""Evaluate one detector on a fixed split; private images and predictions stay local."""
import argparse
import csv
import gc
import json
import statistics
import sys
import time
import zipfile
from pathlib import Path
import numpy as np
import torch
from PIL import Image,ImageDraw
from pycocotools import mask
from detector import artifact_hash,load_detector
from prepare import BASE,CLASSES
from score import metrics,operating_point

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from src.vericlaim.specialists.vision.observations import load_photo

MODELS=["ml2","xcar","autops8","autops11","autops26","yolov8s-worldv2"]
ALIASES={"bosse":"dent","dechirure":"tear","phare_casse":"broken_lamp","piece_manquante":"missing_part",
         "rayure_peinture":"paint_scratch","trou":"puncture","vitre_brisee":"broken_glass",
         "scratch":"paint_scratch","glass_shatter":"broken_glass","lamp_broken":"broken_lamp",
         "mop_lom":"dent","tray_son":"paint_scratch","mat_bo_phan":"missing_part","rach":"tear",
         "be_den":"broken_lamp","thung":"puncture","vo_kinh":"broken_glass","missing_parts":"missing_part"}
COMMON=["dent","paint_scratch"]
OUT=ROOT/"eval/vision/results"


def canonical(name):
    key=name.lower().strip().replace(" ","_").replace("-","_")
    key=ALIASES.get(key,key)
    return key if key in CLASSES else None


def model_file(name):
    path=BASE/(name+".pt")
    if name=="ml2" and not path.exists():
        with zipfile.ZipFile(BASE/"ml2.zip") as z:
            if "best/data.pkl" in z.namelist():
                import shutil
                shutil.copyfile(BASE/"ml2.zip",path)
                return path
            choices=[p for p in z.infolist() if Path(p.filename).name=="best.pt" and p.file_size<500_000_000]
            if len(choices)!=1: raise ValueError("ambiguous ML2 archive")
            path.write_bytes(z.read(choices[0]))
    return path


def detections(result,image_id,shape):
    boxes=result.boxes
    names=result.names
    polygons=result.masks.xy if result.masks is not None else []
    records=[]
    for i,(xy,score,cls) in enumerate(zip(boxes.xyxy.cpu().tolist(),boxes.conf.cpu().tolist(),boxes.cls.cpu().tolist())):
        x,y,u,v=xy
        name=names[int(cls)]
        label=canonical(name)
        p={"image_id":image_id,"native":name,"score":score,"bbox":[x,y,u-x,v-y],
           "category_id":CLASSES.index(label)+1 if label else 0}
        if i<len(polygons) and len(polygons[i])>=3:
            rle=mask.merge(mask.frPyObjects([polygons[i].flatten().tolist()],*shape))
            rle["counts"]=rle["counts"].decode("ascii")
            p["segmentation"]=rle
        records.append(p)
    return records


def run(name,split,truth,device="cuda:0"):
    path=model_file(name)
    torch.manual_seed(42)
    start=time.perf_counter()
    model=load_detector(path)
    gpu=device.startswith("cuda")
    dml=device=="dml"
    if dml:
        from dml import DmlDetector
        model=DmlDetector(model,path,artifact_hash(path))
    else:
        model.to(device)
    if gpu: torch.cuda.synchronize()
    load_s=time.perf_counter()-start
    params=dict(imgsz=640,device=device,batch=1,conf=.001,iou=.7,max_det=100,verbose=False,save=False)
    model.predict(np.zeros((640,640,3),dtype=np.uint8),**params)
    if gpu:
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
    preds,latencies,log=[],[],[]
    native={str(i):n for i,n in model.names.items()}
    eligible={CLASSES.index(c)+1 for n in native.values() if (c:=canonical(n))}
    same=[CLASSES.index(c)+1 for c in COMMON]
    workspace=BASE/"runs"/(split+"-dml" if dml else split if gpu or split=="smoke" else split+"-cpu")/name
    workspace.mkdir(parents=True,exist_ok=True)
    controls=[{"id":-i,"file_name":str(p)} for i,p in enumerate(
        [BASE/"control-329429.jpg",BASE/"control-29171275.jpg"],1) if p.exists()]
    for item in truth["images"]+controls:
        source=BASE/"prepared"/item["file_name"] if item["id"]>0 else Path(item["file_name"])
        try:
            image,stats,reasons=load_photo(source)
            if gpu: torch.cuda.synchronize()
            clock=time.perf_counter()
            result=model.predict(image,**params)[0]
            if gpu: torch.cuda.synchronize()
            elapsed=(time.perf_counter()-clock)*1000
            records=detections(result,item["id"],(image.height,image.width))
            if item["id"]>0:
                latencies.append(elapsed)
                preds.extend(records)
                if item["id"]<=3:
                    Image.fromarray(result.plot(conf=True)[:,:,::-1]).save(workspace/f"example-{item['id']}.jpg")
            log.append({"id":item["id"],"elapsed_ms":elapsed,"quality_flags":reasons,"quality":stats,
                        "display_hits":sum(p["score"]>=.25 for p in records),"status":"ok"})
        except Exception as exc:
            log.append({"id":item["id"],"status":"error","error":str(exc)[:400]})
    (workspace/"predictions.json").write_text(json.dumps(preds))
    (workspace/"images.jsonl").write_text("\n".join(map(json.dumps,log)))
    rows=[p for p in log if p["id"]>0]
    negatives=[p for p in log if p["id"]<0 and p["status"]=="ok"]
    if not latencies: raise RuntimeError(f"all predictions failed: {log[:1]}")
    if not eligible: raise ValueError(f"no verified label mapping for {native}")
    op,errors=operating_point(truth,preds,eligible)
    (workspace/"errors.json").write_text(json.dumps(errors))
    return {"model":name,"status":"measured","split":split,"sha256":artifact_hash(path),"bytes":path.stat().st_size,
            "device":torch.cuda.get_device_name(0) if gpu else model.device_name if dml else "CPU",
            "backend":device,"provider_events":model.profile() if dml else None,
            "peak_nvidia_device_used_mib":max(model.samples,default=None) if dml else None,
            "resolution":640,"batch":1,"precision_mode":"fp32",
            "native_classes":native,"mapped_categories":[CLASSES[c-1] for c in sorted(eligible)],"load_s":load_s,
            "images":len(rows),"errors":sum(p["status"]=="error" for p in rows),
            "inconclusive_rate":sum(p.get("display_hits",0)==0 for p in rows)/len(rows),
            "negative_images":len(negatives),"negative_fp_images":sum(p["display_hits"]>0 for p in negatives),
            "negative_attempted":len(controls),
            "mean_ms":statistics.mean(latencies),"p95_ms":float(np.percentile(latencies,95)),
            "peak_torch_mib":torch.cuda.max_memory_allocated()/2**20 if gpu else None,"operating_point":op,
            "box":metrics(truth,preds,eligible,"bbox"),
            "common_box":metrics(truth,preds,same,"bbox") if set(same)<=eligible else None,
            "common_mask":metrics(truth,preds,same,"segmentation") if model.task=="segment" and set(same)<=eligible else None,
            "mask":metrics(truth,preds,eligible,"segmentation") if model.task=="segment" else None}


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--models",nargs="+",choices=MODELS,default=MODELS)
    parser.add_argument("--split",choices=["development","protected","smoke"],default="development")
    parser.add_argument("--device",choices=["cpu","cuda:0","dml"],default="cuda:0")
    args=parser.parse_args()
    truth=json.loads((BASE/"prepared"/(args.split+".json")).read_text())
    if args.device=="dml":
        OUT=OUT/"dml"
    elif args.device=="cpu" and args.split!="smoke":
        OUT=OUT/"cpu"
    OUT.mkdir(parents=True,exist_ok=True)
    for name in args.models:
        try:
            row=run(name,args.split,truth,args.device)
        except Exception as exc:
            row={"model":name,"split":args.split,"status":"failed","error":str(exc)[:1400]}
        (OUT/f"{args.split}-{name}.json").write_text(json.dumps(row,indent=2))
        print(name,row["status"],row.get("error",row.get("p95_ms")),flush=True)
        gc.collect()
        torch.cuda.empty_cache()
