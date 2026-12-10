"""Export the measured development runs. Failed candidates keep empty metric cells."""
import csv
import json
import math
from pathlib import Path

OUT = Path(__file__).with_name("results")


def main():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rows = []
    for path in sorted(OUT.glob("development-*.json")):
        result = json.loads(path.read_text())
        row = {k:result.get(k) for k in ("model","status","images","errors","mean_ms","p95_ms",
                                          "peak_torch_mib","bytes","load_s","inconclusive_rate","error")}
        row["peak_nvidia_device_used_mib"]=result.get("peak_nvidia_device_used_mib")
        for key in ("box","common_box","mask","common_mask"):
            row[key+"_ap"] = (result.get(key) or {}).get("map50_95")
        op = result.get("operating_point",{})
        for key in ("precision","recall","f1"):
            row[key] = op.get(key)
        for label in ("dent","paint_scratch"):
            row[label+"_recall"] = op.get("per_class",{}).get(label,{}).get("recall")
        negatives = result.get("negative_images",0)
        row["negative_n"] = negatives
        row["negative_fp_rate"] = result["negative_fp_images"]/negatives if negatives else None
        rows.append(row)
        counts = op.get("confusion_counts",[])
        if counts:
            with (OUT/(result["model"]+"-confusion.csv")).open("w",newline="") as f:
                w=csv.DictWriter(f,fieldnames=["actual","predicted","count"])
                w.writeheader()
                w.writerows(counts)
    if not rows:
        raise SystemExit("No development run records found")
    with (OUT/"development.csv").open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    usable=[r for r in rows if r["common_box_ap"] is not None]
    if usable:
        fig,(a,b)=plt.subplots(1,2,figsize=(11,4),layout="constrained")
        for axis,key,title in [(a,"common_box_ap","Dent and paint scratch · box AP50–95"),
                               (b,"p95_ms","Warm inference · p95 milliseconds")]:
            axis.barh([r["model"] for r in usable],[r[key] for r in usable])
            axis.set_title(title)
        fig.savefig(OUT/"development.png",dpi=160)
        plt.close(fig)
    rankings={}
    memory_col="peak_nvidia_device_used_mib" if OUT.name=="dml" else "peak_torch_mib"
    for track in ("localization","segmentation"):
        group=[r for r in usable if r.get("errors")==0 and r.get("negative_n")==2
               and all(r.get(k) is not None for k in ("dent_recall","paint_scratch_recall",memory_col))
               and (track=="localization" or r["common_mask_ap"] is not None)]
        if len(group)<2:
            rankings[track]={"status":"insufficient comparable complete runs"}
            continue
        fastest=min(r["p95_ms"] for r in group)
        smallest=min(r[memory_col] for r in group)
        scores=[]
        for r in group:
            score=(.30*r["common_box_ap"]+.25*(r["dent_recall"]+r["paint_scratch_recall"])/2
                   +.15*(1-r["negative_fp_rate"])+.15*fastest/r["p95_ms"]
                   +.05*smallest/r[memory_col])
            score=(score+.10*r["common_mask_ap"]) if track=="segmentation" else score/.90
            scores.append({"model":r["model"],"development_score":score})
        rankings[track]={"status":"engineering comparison; review source rights and negative-control uncertainty",
                         "ranking":sorted(scores,key=lambda r:-r["development_score"])}
    (OUT/"selection.json").write_text(json.dumps(rankings,indent=2))


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--backend",choices=["cuda","cpu","dml"],default="cuda")
    backend=parser.parse_args().backend
    if backend!="cuda":OUT=OUT/backend
    main()
