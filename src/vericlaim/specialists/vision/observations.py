"""Local image observations and a bounded Ollama vision request."""
import base64
import hashlib
import io
import json
import math
import time
import urllib.request
from PIL import Image, ImageOps


def load_photo(path):
    import cv2
    import numpy as np
    if path.stat().st_size>30_000_000:
        raise ValueError("input byte limit")
    with Image.open(path) as raw:
        if raw.width*raw.height>32_000_000:
            raise ValueError("pixel limit")
        image=ImageOps.exif_transpose(raw).convert("RGB")
    small=image.copy()
    small.thumbnail((640,640))
    gray=cv2.cvtColor(np.asarray(small),cv2.COLOR_RGB2GRAY)
    stats={"laplacian_variance":float(cv2.Laplacian(gray,cv2.CV_64F).var()),
           "dark_fraction":float((gray<10).mean()),"bright_fraction":float((gray>245).mean())}
    reasons=[]
    if min(image.size)<64: reasons.append("small_image")
    if stats["dark_fraction"]>.98 or stats["bright_fraction"]>.98: reasons.append("clipped_image")
    if stats["laplacian_variance"]<2: reasons.append("blur_candidate")
    return image,stats,reasons


def encode(image):
    thumb=image.copy()
    thumb.thumbnail((640,640))
    buf=io.BytesIO()
    thumb.save(buf,format="JPEG",quality=88)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def structured_reply(prompt, schema, media, model, port, token_limit=700):
    """Use the installed Qwen3-VL chat template in final-answer mode with ordered image slots."""
    slots = "\n".join(f"[img-{i}]" for i in range(len(media)))
    template = (f"<|im_start|>user\n{slots}\n{prompt}\nReturn JSON matching {json.dumps(schema)}."
                "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n")
    body = {"model": model, "raw": True, "stream": False, "prompt": template, "images": media,
            "format": schema, "options": {"temperature": 0, "seed": 42, "num_ctx": 8192,
                                          "num_predict": token_limit, "stop": ["<|im_end|>"]}}
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/generate", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=100) as response:
        raw = json.load(response)
    if raw.get("done_reason") == "length":
        raise ValueError("generation token limit reached")
    return json.loads(raw["response"])


def observe(image, detections, attachment_id, revision, model="qwen3-vl:4b", port=11435):
    started=time.perf_counter()
    width,height=image.size
    regions=[]
    media=[encode(image)]
    for hit in detections[:2]:
        x,y,u,v=hit["bbox_xyxy"]
        if not (0<=x<u<=1 and 0<=y<v<=1): raise ValueError("invalid region geometry")
        pad=.05
        crop=image.crop((math.floor(max(0,x-pad)*width),math.floor(max(0,y-pad)*height),
                         math.ceil(min(1,u+pad)*width),math.ceil(min(1,v+pad)*height)))
        regions.append(hit["region_id"])
        media.append(encode(crop))
    damage=["dent","paint_scratch","tear","missing_part","broken_lamp","puncture","broken_glass","unknown"]
    fields={"region_id":{"type":"string","enum":regions or ["full"]},"damage":{"type":"string","enum":damage},
            "visible_severity":{"type":"string","enum":["minor","moderate","severe","unknown"]},
            "part":{"type":"string","maxLength":80},"uncertain":{"type":"boolean"}}
    schema={"type":"object","properties":{"observations":{"type":"array","maxItems":8,
            "items":{"type":"object","properties":fields,"required":list(fields),"additionalProperties":False}}},
            "required":["observations"],"additionalProperties":False}
    prompt=("Inspect visible vehicle damage. First image is the full scene. Subsequent crops in order: "
            +json.dumps(regions)+". Report only visible findings, using the supplied IDs. Use unknown when unclear. "
            "An empty list means no visible finding. Use unknown severity unless visually supported. "
            "Return JSON with observations containing region_id, damage, part, visible_severity and uncertain. "
            "Use only these damage labels: "+", ".join(damage)+". Be concise.")
    observations=structured_reply(prompt,schema,media,model,port)["observations"]
    if not isinstance(observations,list) or len(observations)>8: raise ValueError("invalid observation list")
    evidence=[]
    for i,obs in enumerate(observations):
        if (set(obs)!=set(fields) or obs["region_id"] not in (regions or ["full"]) or
                obs["damage"] not in damage or obs["visible_severity"] not in fields["visible_severity"]["enum"]
                or type(obs["uncertain"]) is not bool or
                not isinstance(obs["part"],str) or not 1<=len(obs["part"])<=80):
            raise ValueError("invalid semantic observation")
        tag=hashlib.sha256(attachment_id.encode()).hexdigest()[:20]
        evidence.append({"evidence_id":f"ev-image-{tag}-vl-{i}","source_type":"image",
            "source_ref":attachment_id+"#"+obs["region_id"],"claim":f"Model reports {obs['damage']} at {obs['part']}.",
            "confidence":0.0,"attributes":{**obs,"model_revision":revision,"verification":"unverified",
            "confidence_basis":"uncalibrated; zero credit until reviewed"}})
    return {"profile":"live","strategy":"full_plus_crops" if regions else "full_only",
            "status":"ok","observations":observations,"evidences":evidence,"model_revision":revision,
            "elapsed_ms":1000*(time.perf_counter()-started)}
