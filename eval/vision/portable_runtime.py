"""Install the portable Windows/Vulkan subset of the official Ollama archive."""
import concurrent.futures
import zipfile
import struct
import time
import zlib
from pathlib import PurePosixPath

import requests
from fetch import CACHE
from sample_archive import RemoteFile


def main():
    url="https://github.com/ollama/ollama/releases/download/v0.40.21/ollama-windows-amd64.zip"
    with requests.get(url,headers={"Range":"bytes=0-0"},stream=True,timeout=60) as r:
        r.raise_for_status()
        endpoint=r.url
        total=int(r.headers["Content-Range"].split("/")[-1])
    target=CACHE/"ollama-portable"
    chunks=CACHE/"runtime-ranges"
    chunks.mkdir(exist_ok=True)
    def read(bounds):
        begin,end=bounds
        path=chunks/f"{begin}-{end}"
        if path.exists() and path.stat().st_size==end-begin+1:return path.read_bytes()
        for retry in range(8):
            try:
                resp=requests.get(endpoint,headers={"Range":f"bytes={begin}-{end}"},timeout=35)
                if resp.headers.get("Content-Range")==f"bytes {begin}-{end}/{total}" and len(resp.content)==end-begin+1:
                    path.write_bytes(resp.content)
                    return resp.content
            except requests.RequestException:pass
            time.sleep(1+retry)
        raise ValueError(f"range failed at {begin}")
    with zipfile.ZipFile(RemoteFile(endpoint,total,lambda _,lo,hi:read((lo,hi)))) as archive:
        table=[{"name":i.filename,"offset":i.header_offset,"size":i.file_size,
                "compressed":i.compress_size,"crc":i.CRC} for i in archive.infolist()]
    with concurrent.futures.ThreadPoolExecutor(12) as pool:
        for member in table:
            name=member["name"]
            if name.endswith("/") or "/cuda_" in name:continue
            dest=(target/PurePosixPath(name)).resolve()
            if not dest.is_relative_to(target.resolve()):raise ValueError("archive path")
            if dest.exists() and zlib.crc32(dest.read_bytes())==member["crc"]:continue
            start=member["offset"]
            header=read((start,start+29))
            fields=struct.unpack("<IHHHHHIIIHH",header)
            if fields[0]!=0x04034b50:raise ValueError("archive revision changed")
            start+=30+fields[-1]+fields[-2]
            end=start+member["compressed"]
            blob=b"".join(pool.map(read,[(i,min(end,i+131072)-1) for i in range(start,end,131072)]))
            raw=zlib.decompress(blob,-15) if fields[3]==8 else blob
            if len(raw)!=member["size"] or zlib.crc32(raw)!=member["crc"]:raise ValueError("archive member integrity")
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(raw)
            print(name,flush=True)


if __name__=="__main__":main()
