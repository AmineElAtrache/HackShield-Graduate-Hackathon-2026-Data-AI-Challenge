"""Export a restricted-loaded detector and run its graph on the NVIDIA DXGI adapter."""
import ctypes
import json
import time
import uuid
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import onnxruntime as ort
import torch
from ultralytics.data.augment import LetterBox
from ultralytics.models.yolo.detect.predict import DetectionPredictor
from ultralytics.models.yolo.segment.predict import SegmentationPredictor


def nvidia_adapter():
    class Description(ctypes.Structure):
        _fields_=[("name",ctypes.c_wchar*128),("vendor",ctypes.c_uint),("device",ctypes.c_uint),
                  ("subsys",ctypes.c_uint),("revision",ctypes.c_uint),("vram",ctypes.c_size_t),
                  ("system",ctypes.c_size_t),("shared",ctypes.c_size_t),("luid",ctypes.c_longlong)]
    def method(obj,slot,ret,*args):
        table=ctypes.cast(obj,ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        return ctypes.WINFUNCTYPE(ret,ctypes.c_void_p,*args)(table[slot])
    iid=ctypes.create_string_buffer(uuid.UUID("7b7166ec-21c7-44ae-b21a-c9ae321ae369").bytes_le)
    factory=ctypes.c_void_p()
    hr=ctypes.windll.dxgi.CreateDXGIFactory(ctypes.byref(iid),ctypes.byref(factory))
    if hr: raise RuntimeError(f"DXGI factory failed: {hr}")
    try:
        for index in range(16):
            adapter=ctypes.c_void_p()
            if method(factory,7,ctypes.c_long,ctypes.c_uint,ctypes.POINTER(ctypes.c_void_p))(factory,index,ctypes.byref(adapter)): break
            try:
                desc=Description()
                if method(adapter,8,ctypes.c_long,ctypes.POINTER(Description))(adapter,ctypes.byref(desc))==0 and desc.vendor==0x10de:
                    return index,desc.name
            finally:method(adapter,2,ctypes.c_ulong)(adapter)
    finally:method(factory,2,ctypes.c_ulong)(factory)
    raise RuntimeError("NVIDIA adapter unavailable")


class DmlDetector:
    def __init__(self,model,checkpoint,sha):
        self.names=model.names
        self.task=model.task
        index,self.device_name=nvidia_adapter()
        if "DmlExecutionProvider" not in ort.get_available_providers():
            raise RuntimeError("DirectML provider unavailable")
        dest=checkpoint.parent/"onnx"/(sha+"-640.onnx")
        dest.parent.mkdir(exist_ok=True)
        if not dest.exists():
            network=model.model.float().eval()
            head=network.model[-1]
            head.export=True
            head.format="onnx"
            head.dynamic=False
            tmp=dest.with_suffix(".partial.onnx")
            with torch.no_grad():
                torch.onnx.export(network,torch.zeros(1,3,640,640),str(tmp),opset_version=17,
                                  dynamo=False,input_names=["images"],external_data=False)
            tmp.replace(dest)
        opts=ort.SessionOptions()
        opts.enable_mem_pattern=False
        opts.execution_mode=ort.ExecutionMode.ORT_SEQUENTIAL
        opts.enable_profiling=True
        opts.profile_file_prefix=str(dest.parent/(checkpoint.stem+"-profile"))
        self.session=ort.InferenceSession(str(dest),sess_options=opts,providers=[
            ("DmlExecutionProvider",{"device_id":str(index)}),"CPUExecutionProvider"])
        if self.session.get_providers()[0]!="DmlExecutionProvider":raise RuntimeError("DirectML initialization failed")
        self.session.disable_fallback()
        cls=SegmentationPredictor if self.task=="segment" else DetectionPredictor
        self.processor=cls(overrides={"conf":.001,"iou":.7,"max_det":100,"verbose":False,"save":False})
        self.processor.model=SimpleNamespace(names=self.names,end2end=getattr(model.model,"end2end",False))
        self.processor.batch=(["photo"],None,None)
        self.resize=LetterBox((640,640),auto=False)
        self.samples=[]
        self.stop_sampling=threading.Event()
        self.sampler=threading.Thread(target=self.sample_memory,daemon=True)
        self.sampler.start()

    def sample_memory(self):
        while not self.stop_sampling.is_set():
            try:
                reading=subprocess.check_output(["nvidia-smi","--query-gpu=name,memory.used",
                    "--format=csv,noheader,nounits"],text=True,timeout=4)
                for line in reading.splitlines():
                    name,value=line.rsplit(",",1)
                    if name.strip()==self.device_name:self.samples.append(int(value.strip()))
            except (OSError,ValueError,subprocess.SubprocessError):pass
            self.stop_sampling.wait(.5)

    def predict(self,image,**kwargs):
        self.processor.args.conf=kwargs.get("conf",.001)
        self.processor.args.iou=kwargs.get("iou",.7)
        self.processor.args.max_det=kwargs.get("max_det",100)
        original=np.ascontiguousarray(np.asarray(image)[:,:,::-1])
        sample=self.resize(image=original)[:,:,::-1].transpose(2,0,1)
        tensor=np.ascontiguousarray(sample[None],dtype=np.float32)/255
        outputs=[torch.from_numpy(a) for a in self.session.run(None,{"images":tensor})]
        return self.processor.postprocess(outputs if self.task=="segment" else outputs[0],torch.from_numpy(tensor),[original])

    def profile(self):
        self.stop_sampling.set()
        self.sampler.join(5)
        path=Path(self.session.end_profiling())
        counts={}
        for event in json.loads(path.read_text()):
            provider=event.get("args",{}).get("provider")
            if provider:counts[provider]=counts.get(provider,0)+1
        if not counts.get("DmlExecutionProvider"):raise ValueError("No recorded DirectML execution")
        return counts
