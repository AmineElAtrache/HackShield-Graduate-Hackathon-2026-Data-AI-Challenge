"""Verify scoring at both endpoints before using any candidate's results."""
import json
from pycocotools import mask
from prepare import BASE
from score import metrics,operating_point


if __name__=="__main__":
    truth=json.loads((BASE/"prepared/development.json").read_text())
    dims={i["id"]:(i["height"],i["width"]) for i in truth["images"]}
    cats=[c["id"] for c in truth["categories"]]
    reference=[]
    for ann in truth["annotations"]:
        rle=mask.merge(mask.frPyObjects(ann["segmentation"],*dims[ann["image_id"]]))
        reference.append(dict(ann,segmentation=rle,score=1.0))
    for kind in ("bbox","segmentation"):
        for preds,target in ((reference,1),((),0)):
            report=metrics(truth,preds,cats,kind)
            assert abs(report["map50_95"]-target)<1e-8, report
        print(kind,"perfect and empty endpoint checks passed")
    op,errors=operating_point(truth,reference,cats)
    assert op["f1"]==1 and not errors
    print(op["tp"],"reference instances matched")
