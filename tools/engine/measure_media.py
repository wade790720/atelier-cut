"""Measure reference imagery and project media without changing the sources."""
import json
import sys
from pathlib import Path
import av
import numpy as np
from PIL import Image, ImageOps

_TOOLS = str(Path(__file__).resolve().parents[1])
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
from studio import ROOT, IMAGE

REF = ROOT/'references'
K_DOCS = ROOT/'knowledge'
K = K_DOCS/'data'
PROJECT = ROOT/'projects/261218-S01-2026Recap'
WORK = ROOT/'experiments/recap/work'

def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=1),encoding='utf8')

def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))

def measure(path, raw):
    if path.suffix.lower() in IMAGE:
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im)
            return dict(size=im.size,rgb=np.asarray(im.convert('RGB').resize((1,1)))[0,0].tolist())
    with av.open(str(path)) as media:
        v = media.streams.video[0]
        v.thread_count=2
        length=float(v.duration*v.time_base if v.duration else media.duration/1e6)
        info=dict(duration=length,size=[v.width,v.height],fps=float(v.average_rate or 0),
                  audio=bool(media.streams.audio),samples=[])
        prev=None
        if not raw:
            v.codec_context.skip_frame='NONKEY'
        last=-1
        for f in media.decode(v):
            t=float(f.time or 0)
            if t-last < (0.12 if raw else 0.8): continue
            last=t
            a=f.to_ndarray(format='rgb24',width=48,height=48).astype(float)
            y=a @ [0.2126,0.7152,0.0722]
            delta=0 if prev is None else abs(y-prev).mean()
            info['samples'].append([round(t,3),round(y.mean(),2),round(y.std(),2),round(float(delta),2),*a.mean((0,1)).round().astype(int).tolist()])
            prev=y
        if not info['samples']: raise ValueError(path)
        return info

def scan(folder,out,raw):
    data={}
    for p in sorted(folder.rglob('*')):
        if p.suffix.lower() not in IMAGE|{'.mp4','.mov'}: continue
        key=p.relative_to(folder).as_posix()
        cache=out.parent/'metrics'/(key+'.json')
        if cache.exists() and cache.stat().st_mtime>=max(p.stat().st_mtime,Path(__file__).stat().st_mtime):
            info=read(cache)
        else:
            info=measure(p,raw)
            write(cache,info)
        data[key]=dict(metrics=cache.relative_to(out.parent).as_posix(),**{k:v for k,v in info.items() if k!='samples'},count=len(info.get('samples',[])))
    write(out,data)
    print(folder,len(data),flush=True)

if __name__=='__main__':
    scan(REF,K/'media.json',False)
    scan(PROJECT/'raw',WORK/'assets.json',True)
