"""Cache normalized CLIP text embeddings for the frozen YOLO-World prompts."""
import json
import numpy as np
import requests
from recover import retrieve,CACHE

PROMPTS=["dent","scratch","broken lamp","broken glass","missing part","tear","puncture"]


def main():
    import onnxruntime as ort
    from tokenizers import Tokenizer
    repo="Xenova/clip-vit-base-patch32"
    rev="6b7c523703ae26e39be4b03774966f8571c7f523"
    files=requests.get(f"https://huggingface.co/api/models/{repo}/tree/{rev}/onnx",timeout=45).json()
    f=next(x for x in files if x["path"]=="onnx/text_model.onnx")
    path=CACHE/"clip-text.onnx"
    retrieve(f"https://huggingface.co/{repo}/resolve/{rev}/{f['path']}",path,f["size"],f["lfs"]["oid"])
    r=requests.get(f"https://huggingface.co/{repo}/resolve/{rev}/tokenizer.json",timeout=60)
    r.raise_for_status()
    tok=Tokenizer.from_str(r.text)
    session=ort.InferenceSession(str(path),providers=["CPUExecutionProvider"])
    embeddings=[]
    for prompt in PROMPTS:
        ids=np.asarray([tok.encode(prompt).ids],dtype=np.int64)
        feed={"input_ids":ids,"attention_mask":np.ones_like(ids)}
        vectors=session.run(["text_embeds"],{i.name:feed[i.name] for i in session.get_inputs()})[0]
        embeddings.append(vectors[0]/np.linalg.norm(vectors[0]))
    np.save(CACHE/"world-prompts.npy",np.asarray(embeddings,dtype=np.float32))
    (CACHE/"world-prompts.json").write_text(json.dumps({"encoder":repo,"revision":rev,"prompts":PROMPTS,
        "sha256":f["lfs"]["oid"]},indent=2))


if __name__=="__main__":main()
