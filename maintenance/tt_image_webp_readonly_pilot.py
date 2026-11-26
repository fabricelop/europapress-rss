#!/usr/bin/env python3
"""Read-only pilot: compare three genuine TT V2 originals and WebP copies."""
from PIL import Image, ImageOps, ImageChops, ImageStat
from io import BytesIO
from pathlib import Path
import hashlib, json, math, urllib.request

REPO="fabricelop/europapress-rss"
REF="00a12c2e6e138b01c0d6e6a90a22b52e6d8bd55d"
PREFIX="v2/ttendencias/generated-images/"
SAMPLES=[
("trv2-253ee6d66d03ca208210401a-r1-a064f3f02fef382f39438211.png","97fe4fec9dfd631182b54366e36505c5671f3cb6"),
("trv2-d242b8fe1236b106a6b9a7c3-r1-23500b35c73453624449585f.png","ffd1c6304870ccefa0ecf8fcea4b7fdfcd2f23e3"),
("trv2-5038163b849d501501eecb3e-r2-591a7756c675b77d3503b68d.png","93aea6316b85a952f2a13e84aaaf4abf0bff2abc")]
def get_original(name,sha):
    url=f"https://raw.githubusercontent.com/{REPO}/{REF}/{PREFIX}{name}"
    with urllib.request.urlopen(url,timeout=90) as r:
        raw=r.read(8*1024*1024+1)
    if len(raw)>8*1024*1024 or hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()!=sha:
        raise ValueError("Original hash mismatch")
    return raw
def rgb(raw):
    with Image.open(BytesIO(raw)) as img:
        img.load()
        im=ImageOps.exif_transpose(img).convert("RGBA")
        bg=Image.new("RGBA",im.size,"white")
        return Image.alpha_composite(bg,im).convert("RGB")
def encode(im,quality):
    b=BytesIO(); im.save(b,format="WEBP",quality=quality,method=4)
    return b.getvalue()
def psnr(a,b):
    mse=sum(ImageStat.Stat(ImageChops.difference(a,b)).rms[i]**2 for i in range(3))/3
    return round(10*math.log10(255**2/mse),2) if mse else None
def main():
    folder=Path.home()/"TTActualidad-WebP-Piloto"
    folder.mkdir(exist_ok=True)
    rows=[]
    for idx,(name,sha) in enumerate(SAMPLES,1):
        raw=get_original(name,sha); im=rgb(raw)
        im.thumbnail((1536,1536),Image.Resampling.LANCZOS)
        (folder/f"{idx}-original.png").write_bytes(raw)
        row={"sample":idx,"original_bytes":len(raw),"preview_dimensions":im.size,"variants":[]}
        for q in (90,85,80):
            data=encode(im,q); decoded=rgb(data)
            if decoded.size!=im.size: raise ValueError("WebP dimension mismatch")
            path=folder/f"{idx}-webp-q{q}.webp"; path.write_bytes(data)
            row["variants"].append({"quality":q,"bytes":len(data),"psnr_db":psnr(im,decoded),"reduction_pct":round(100*(1-len(data)/len(raw)),2)})
        rows.append(row)
        print("SAMPLE="+json.dumps(row),flush=True)
    result={"remote_writes":0,"samples":rows}
    (folder/"result.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
    print("PILOT_RESULT="+json.dumps(result),flush=True)
    print("LOCAL_FOLDER="+str(folder),flush=True)
if __name__=="__main__": main()
