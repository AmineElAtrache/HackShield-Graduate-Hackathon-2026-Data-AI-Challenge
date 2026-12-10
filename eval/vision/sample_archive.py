"""Fetch the fixed sample first when a full VehiDE transfer is still running."""
import concurrent.futures
import io
import json
import random
import re
import subprocess
import zipfile
from pathlib import Path
import requests
from prepare import BASE, group
from large_assets import DATA


class RemoteFile(io.RawIOBase):
    def __init__(self,url,size,reader=None):
        self.url,self.size,self.pos=url,size,0
        self.reader=reader or get_range

    def seekable(self): return True

    def tell(self): return self.pos

    def seek(self,offset,whence=0):
        self.pos=(0,self.pos,self.size)[whence]+offset
        return self.pos

    def read(self,n=-1):
        end=self.size if n<0 else min(self.size,self.pos+n)
        if self.pos>=end: return b""
        data=self.reader(self.url,self.pos,end-1)
        self.pos=end
        return data


def get_range(url,start,end):
    # Reuse completed chunks from the full transfer, including both annotation files.
    block=8*1024**2
    files=[BASE/"vehide.full.zip.parts"/str(i) for i in range(start//block,end//block+1)]
    if files and all(p.exists() and p.stat().st_size==block for p in files):
        blob=b"".join(p.read_bytes() for p in files)
        offset=start%block
        return blob[offset:offset+end-start+1]
    if end-start+1>512*1024:
        ranges=[(i,min(end,i+256*1024-1)) for i in range(start,end+1,256*1024)]
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            return b"".join(pool.map(lambda bounds:get_range(url,*bounds),ranges))
    for _ in range(3):
        try:
            r=requests.get(url,headers={"Range":f"bytes={start}-{end}"},timeout=30)
            if (r.status_code==206 and len(r.content)==end-start+1
                    and r.headers.get("Content-Range","").startswith(f"bytes {start}-{end}/")):
                return r.content
        except requests.RequestException:
            continue
    raise ValueError(f"range unavailable: {start}-{end}")


def main():
    import struct,zlib
    source=BASE/"vehide.full.zip"
    local=source.is_file()
    if not local:
        headers=subprocess.check_output(["curl.exe","-fsS","-D","-","-o","NUL",DATA],text=True)
        url=re.search(r"(?im)^location: (.+)$",headers).group(1).strip()
        with requests.get(url,headers={"Range":"bytes=0-0"},stream=True,timeout=20) as r:
            size=int(r.headers["Content-Range"].split("/")[-1])
        source=RemoteFile(url,size)
    with zipfile.ZipFile(source) as remote:
        names=["0Train_via_annos.json","0Val_via_annos.json"]
        rows={n:remote.read(n) for n in names}
        train,val=[json.loads(rows[n]) for n in names]
        members={Path(i.filename).name:i for i in remote.infolist()}
        groups={}
        for n in sorted(val):
            if n not in train and n in members:
                groups.setdefault(group(n),n)
        keys=sorted(groups)
        random.Random(20261209).shuffle(keys)
        chosen=[members[groups[k]] for k in keys[:280]]
        def fetch(info):
            if local:
                return info.filename,remote.read(info)
            pos=info.header_offset
            data=get_range(url,pos,min(pos+info.compress_size+1023,size-1))
            lengths=struct.unpack_from("<HH",data,26)
            begin=30+sum(lengths)
            payload=data[begin:begin+info.compress_size]
            blob=zlib.decompress(payload,-15) if info.compress_type==zipfile.ZIP_DEFLATED else payload
            if len(blob)!=info.file_size or zlib.crc32(blob)!=info.CRC: raise ValueError("CRC mismatch")
            return info.filename,blob
        with zipfile.ZipFile(BASE/"sample.partial","w") as out:
            for name,data in rows.items():out.writestr(name,data)
            with concurrent.futures.ThreadPoolExecutor(12) as pool:
                for name,data in pool.map(fetch,chosen):
                    out.writestr(name,data)
        (BASE/"sample.partial").replace(BASE/"sample.zip")


if __name__=="__main__":main()
