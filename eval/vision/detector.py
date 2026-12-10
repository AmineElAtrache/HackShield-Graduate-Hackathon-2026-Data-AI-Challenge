"""Restricted CPU checkpoint import followed by batch-one GPU prediction."""
import hashlib
import importlib
from pathlib import Path
import torch
from ultralytics import YOLO
from ultralytics.nn.modules.head import Detect

# These are specific classes from the installed runtime, never imports selected
# by a pickle. Unknown architectures fail before model construction.
ALLOWED = {
    "torch.nn": "SiLU Sigmoid BatchNorm2d ModuleList Sequential Conv2d ConvTranspose2d BCEWithLogitsLoss MaxPool2d Upsample Identity Linear AdaptiveAvgPool2d",
    "ultralytics.nn.modules.block": "Attention Bottleneck C2PSA C2f C3k C3k2 DFL PSABlock Proto Proto26 SPPF C2fAttn MaxSigmoidAttnBlock ContrastiveHead BNContrastiveHead ImagePoolingAttn",
    "ultralytics.nn.modules.conv": "Concat Conv DWConv",
    "ultralytics.nn.modules.head": "Detect Segment Segment26 WorldDetect",
    "ultralytics.nn.tasks": "DetectionModel SegmentationModel WorldModel",
    "ultralytics.utils": "IterableSimpleNamespace",
    "ultralytics.utils.loss": "BboxLoss v8SegmentationLoss DFLoss",
    "ultralytics.utils.tal": "TaskAlignedAssigner",
}


def detect_forward(obj, name):
    if obj is Detect and name == "forward":
        return Detect.forward
    raise ValueError("unapproved legacy attribute")


def load_detector(path):
    allowed = [set, (detect_forward, "__builtin__.getattr"), (detect_forward, "builtins.getattr")]
    for module, names in ALLOWED.items():
        imported = importlib.import_module(module)
        allowed.extend(getattr(imported,n) for n in names.split() if hasattr(imported,n))
    with torch.serialization.safe_globals(allowed):
        unknown = torch.serialization.get_unsafe_globals_in_checkpoint(path)
        if unknown:
            raise ValueError(f"unapproved checkpoint globals: {unknown}")
        state = torch.load(path, weights_only=True, map_location="cpu")
    trained = state.get("ema") or state["model"]
    # Construct a fresh network from a bundled architecture and copy tensors.
    # Avoid passing an untrusted .pt directly to the Ultralytics loader.
    config = {"ml2.pt":"yolov8s-seg.yaml","xcar.pt":"yolo11m.yaml","autops8.pt":"yolov8s-seg.yaml",
              "autops11.pt":"yolo11s-seg.yaml","autops26.pt":"yolo26s-seg.yaml",
              "yolov8s-worldv2.pt":"yolov8s-worldv2.yaml"}[path.name]
    wrapper = YOLO(config)
    if path.name != "yolov8s-worldv2.pt":
        cfg = wrapper.model.yaml.copy()
        wrapper.model = type(wrapper.model)(cfg, nc=len(trained.names), verbose=False)
    weights=trained.float().state_dict()
    if path.name=="yolov8s-worldv2.pt":
        # Older World-v2 stores each of the three contrastive-head biases as a scalar.
        for i in range(3):
            key=f"model.22.cv4.{i}.bias"
            if weights[key].shape==():weights[key]=weights[key].reshape(1)
    wrapper.model.load_state_dict(weights, strict=True)
    wrapper.model.names = trained.names
    if path.name=="yolov8s-worldv2.pt":
        import numpy as np
        from world_prompts import PROMPTS
        embeddings=np.load(path.parent/"world-prompts.npy",allow_pickle=False)
        if embeddings.shape!=(len(PROMPTS),512):raise ValueError("invalid CLIP text embeddings")
        wrapper.model.txt_feats=torch.from_numpy(embeddings).unsqueeze(0)
        wrapper.model.model[-1].nc=len(PROMPTS)
        wrapper.model.names=dict(enumerate(PROMPTS))
    return wrapper


def artifact_hash(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()
