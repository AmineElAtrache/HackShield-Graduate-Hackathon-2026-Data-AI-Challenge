"""Reproduce the two separately reviewed, local-only negative controls."""
import hashlib
import json
import requests
from prepare import BASE


def main():
    ids=["329429","29171275"]
    cached=BASE/"commons.json"
    if cached.exists():
        pages=json.loads(cached.read_text(encoding="utf-8"))["query"]["pages"]
    else:
        response=requests.get("https://commons.wikimedia.org/w/api.php",params={
            "action":"query","format":"json","pageids":"|".join(ids),"prop":"imageinfo",
            "iiprop":"url|extmetadata|sha1"},timeout=30,
            headers={"User-Agent":"VeriClaim research benchmark/1.0"})
        response.raise_for_status()
        pages=response.json()["query"]["pages"]
    items=[]
    for pid in ids:
        page=pages[pid]
        info=page["imageinfo"][0]
        path=BASE/f"control-{pid}.jpg"
        if not path.exists():
            r=requests.get(info["url"],timeout=60)
            r.raise_for_status()
            path.write_bytes(r.content)
        with path.open("rb") as stream:
            sha=hashlib.file_digest(stream,"sha1").hexdigest()
        if info.get("sha1") and sha.lower()!=info["sha1"].lower():
            raise ValueError(f"Original file differs from Commons record for {pid}; review before use")
        metadata=info["extmetadata"]
        items.append({"id":pid,"title":page["title"],"url":info["url"],"sha1":sha,
                      "license":metadata["LicenseShortName"]["value"],"author":metadata["Artist"]["value"],
                      "observation":"no obvious exterior damage in reviewed view"})
    (BASE/"control-manifest.json").write_text(json.dumps(items,indent=2),encoding="utf-8")


if __name__=="__main__":main()
