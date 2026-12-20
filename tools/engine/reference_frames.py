import sys
from pathlib import Path

_ENGINE = str(Path(__file__).resolve().parent)
_TOOLS = str(Path(__file__).resolve().parents[1])
for _p in (_ENGINE, _TOOLS):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from measure_media import *
import subprocess
from PIL import ImageDraw
for i,p in enumerate([*sorted((REF/'editing').glob('學習*.mp4')),*REF.glob('characters/*.mp4'),*REF.glob('storytelling/*.mp4')]):
 if p.stem=='學習影片01':
    subprocess.run(['ffmpeg','-loglevel','error','-y','-i',str(p),'-vf','fps=1/43,scale=200:-2,tile=4x3','-frames:v','1',str(K/'first.jpg')],check=True)
    continue
 with av.open(str(p)) as m:
    v=m.streams.video[0]
    dur=float(v.duration*v.time_base)
    print(i,p.name,dur,flush=True)
    a=Image.new('RGB',(800,480))
    for j in range(12):
        t=dur*(j+.25)/12
        m.seek(int(t/v.time_base),stream=v)
        f=next(m.decode(v))
        im=f.to_image()
        im.thumbnail((200,139))
        x,y=j%4*200,j//4*160
        a.paste(im,(x,y))
        ImageDraw.Draw(a).text((x,y+140),str(round(f.time,2)),fill='white')
    a.save(K/f'frames{i}.jpg')
