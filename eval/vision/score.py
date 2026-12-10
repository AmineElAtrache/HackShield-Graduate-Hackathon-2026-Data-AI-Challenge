"""COCO metrics and operating-point errors for a fixed taxonomy and split."""
from collections import Counter
import contextlib
import io
import numpy as np
from pycocotools.coco import COCO
from pycocotools.cocoeval import COCOeval


def metrics(truth, predictions, categories, kind):
    with contextlib.redirect_stdout(io.StringIO()):
        gt=COCO()
        gt.dataset={"info":{},**truth}
        gt.createIndex()
        records=[{k:p[k] for k in ("image_id","category_id","score",kind)} for p in predictions if kind in p]
        if records:
            dt=gt.loadRes(records)
        else:
            dt=COCO()
            dt.dataset={**truth,"annotations":[]}
            dt.createIndex()
        ev=COCOeval(gt,dt,"segm" if kind=="segmentation" else kind)
        ev.params.catIds=sorted(categories)
        ev.evaluate()
        ev.accumulate()
    precision=ev.eval["precision"][:,:,:,0,-1]
    def avg(array):
        x=array[array>=0]
        return float(x.mean()) if x.size else None
    names={c["id"]:c["name"] for c in truth["categories"]}
    return {"map50_95":avg(precision),"map50":avg(precision[0]),
            "per_class_ap":{names[c]:avg(precision[:,:,i]) for i,c in enumerate(sorted(categories))}}


def iou(a,b):
    x,y,w,h=a
    u,v,s,t=b
    area=max(0,min(x+w,u+s)-max(x,u))*max(0,min(y+h,v+t)-max(y,v))
    return area/max(1e-12,w*h+s*t-area)


def operating_point(truth,preds,categories,threshold=.25):
    names={c["id"]:c["name"] for c in truth["categories"]}
    cells=Counter()
    errors=[]
    counts=Counter()
    for im in truth["images"]:
        actual=[p for p in truth["annotations"] if p["image_id"]==im["id"] and p["category_id"] in categories]
        outputs=sorted((p for p in preds if p["image_id"]==im["id"] and p["score"]>=threshold and p["category_id"] in categories),key=lambda p:-p["score"])
        for p in outputs:
            same=[g for g in actual if g["category_id"]==p["category_id"]]
            best=max(same,key=lambda g:iou(p["bbox"],g["bbox"]),default=None)
            label=names[p["category_id"]]
            if best and iou(p["bbox"],best["bbox"])>=.5:
                actual.remove(best)
                cells[label,label]+=1
                counts[label,"tp"]+=1
            else:
                cells["background",label]+=1
                counts[label,"fp"]+=1
                errors.append({"image":im["id"],"kind":"fp","class":label,"box":p["bbox"]})
        for g in actual:
            label=names[g["category_id"]]
            cells[label,"background"]+=1
            counts[label,"fn"]+=1
            errors.append({"image":im["id"],"kind":"fn","class":label,"box":g["bbox"]})
    def rates(tp,fp,fn):
        return {"tp":tp,"fp":fp,"fn":fn,"precision":tp/(tp+fp) if tp+fp else None,
                "recall":tp/(tp+fn) if tp+fn else None,"f1":2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None}
    classes=[names[i] for i in sorted(categories)]
    return {**rates(*(sum(counts[c,k] for c in classes) for k in ("tp","fp","fn"))),
            "per_class":{c:rates(*(counts[c,k] for k in ("tp","fp","fn"))) for c in classes},
            "confusion_counts":[{"actual":a,"predicted":b,"count":v} for (a,b),v in sorted(cells.items())]},errors
