"""Compile formula cards into studio edits. Refuse unsupported or conflicting changes."""
import sys
from pathlib import Path

_ENGINE = str(Path(__file__).resolve().parent)
_TOOLS = str(Path(__file__).resolve().parents[1])
for _p in (_ENGINE, _TOOLS):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from measure_media import K,REF,write,read
import studio

def compile_graph():
    cards=read(K/'techniques.json')
    ops=read(K/'operators.json')
    recipes={}
    def add(key,goal,ids,logic,requires,action=None,**kw):
        recipes[key]=dict(id=key,goal=goal,techniques=ids.split(),operators=logic.split(),
                          requires=requires,action=action,status='hypothesis',**kw)
    add('open','現場聲帶入旅程','sound_first R03 R04 R23','offset','首鏡有原音軌，配樂延後','lead',lead=1.5)
    add('event','讓動作交代完整','R19 R18','protect','事件候選在剪點之間','protect')
    add('build','同一場景的節奏加速','R05 R12 R21','ramp sequence','三個不同來源，鏡長遞減','accelerate',count=3)
    add('release','短暫抽掉配樂，讓現場聲突出','brake R05 R07 R23','subtract contrast','前段有音樂，落點有原聲','duck',
        patch=read(REF/'情緒配方樣本.json')['sequence'][2]['clip_patch'])
    add('end','離場留白','R08 R02','subtract','音樂有淡出，最後一鏡保留結果','tail',fade=.65)
    add('music_handoff','換歌時先用一個聲音接住觀眾，再讓第二首歌進來','note/光是看这个视频就能学到很多剪辑技巧/1 note/光是看这个视频就能学到很多剪辑技巧/4 R07 R23 jcut','sequence subtract',
        '新歌在這一鏡進場，前一首已結束 0.5–4 秒，空檔有音效、台詞、清唱或現場聲','handoff',gap=[.5,4])
    add('think_feel','先用節拍鋪陳，轉折那一刀換成旋律','note/油管大神5分钟剪辑课迅速提升配乐技巧/1 note/油管大神5分钟剪辑课迅速提升配乐技巧/2 R07 R05','contrast sync',
        '相鄰兩首配樂依序標 role: think、role: feel，後者進場離這一刀 0.5 秒內','turn',tolerance=.5)
    for args in [
        ('nostalgia','熟悉感轉為懷念','R01 R24 R08 quote_line','echo offset','同一主題在兩段時間出現'),
        ('portrait','定格建立人物記憶','F1 T2 intro_card R26','protect parallel','輪廓清楚，姓名已確認'),
        ('surprise','先建立節拍再打破','B2 F2 flash_beat R25','repeat contrast sync','重音與動作對齊，避免連續閃光'),
        ('travel','從地名進入場景','T1 T3 T4 chapter R22','reveal sequence','已知地點，字內畫面明亮'),
        ('album','壓縮相似事件','B1 B3 B4 quick_cuts R10','repeat ramp','同一事件有多張不同照片'),
        ('velocity','動作變速跨景','S1 X1 R06 R18','match ramp','方向相符，有足夠幀率'),
        ('lyrics','旋律與文字呼應','O1 O2 R14','sync parallel','有可用歌詞與樂句時間碼'),
        ('depth','人物破框','P1 K0 R26','parallel reveal','有人物遮罩與圖層控制')]:add(*args)
    edges=[]
    def link(a,r,b):edges.append([a,r,b])
    for id,c in cards.items():
        for a in c['atoms']:link(id,'uses','atom/'+a)
        for op in c['operators']:link(id,'uses','op/'+op)
        for r in c.get('rules',[]):link(id,'implements',r)
        if 'family' in c:link(id,'variant_of',c['family'])
    for key,c in recipes.items():
        assert set(c['techniques'])<=cards.keys() and set(c['operators'])<=ops.keys()
        for id in c['techniques']:link('formula/'+key,'uses',id)
        for op in c['operators']:link('formula/'+key,'uses','op/'+op)
    for family,component in [('T1','hollow_title'),('B1','quick_cuts'),('B2','flash_beat'),('F1','intro_card')]:
        if component in cards:link(family,'related_component',component)
    for id,c in cards.items():
        if c['mode'] not in ('sampled','evidence'):continue
        for key,r in recipes.items():
            common=set(c['atoms']) & {a for t in r['techniques'] for a in cards[t]['atoms']}
            if len(common)>=2:link(id,'shares_atoms','formula/'+key)
    for a,b in [('open','event'),('event','build'),('build','release'),('release','end')]:
        link('formula/'+a,'precedes','formula/'+b)
    link('brake','conflicts','overlapping_music_duck')
    link('quick_cuts','conflicts','protected_event')
    write(K/'formulas.json',recipes)
    write(K/'relationships.json',edges)

def compose(e,r,i,events,project=None):
    c=e['clips'][i]
    start=sum((k['out']-k['in'])/k.get('speed',1) for k in e['clips'][:i])
    duration=(c['out']-c['in'])/c.get('speed',1)
    cues=e.get('music_cues',[])
    a=r['action']
    def require(ok):
        if not ok: raise ValueError(r['id']+' '+r['requires'])
    def audible():
        return (not c.get('mute') or 'amb' in c) and any(s['codec_type']=='audio' for s in
                studio.probe(studio.resolve(c['src'],project or studio.ROOT/'experiments/recap'))['streams'])
    if a=='lead':
        require(i==0 and audible() and duration>r['lead'] and all(m['at']>=r['lead'] for m in cues))
        c.setdefault('use',{})['sound_first']={'lead':r['lead']}
    elif a=='protect':
        p=events[c['src'].split('/')[-1]]['peak']
        require(c['in']<p<c['out'] and 'quick_cuts' not in c.get('use',{}))
    elif a=='accelerate':
        group=e['clips'][i:i+r['count']]
        ds=[(k['out']-k['in'])/k.get('speed',1) for k in group]
        require(len({k['src'] for k in group})==r['count'] and all(x>y for x,y in zip(ds,ds[1:])))
    elif a=='duck':
        b=r['patch']['use']['brake']
        t=start-b['dur']
        require(audible() and any(m['at']<=t and m['at']+m['out']-m['in']>start for m in cues))
        require(not any(d['start']<start and d['end']>t for d in studio.expand(e).get('ducks',[])))
        c.setdefault('use',{}).update(r['patch']['use'])
    elif a=='tail':
        require(i==len(e['clips'])-1 and duration>r['fade'] and all(m.get('fade_out') for m in cues))
        c['fade_out']=r['fade']
    elif a in ('handoff','turn'):
        cues=sorted(cues,key=lambda m:m['at'])
        pairs=list(zip(cues,cues[1:]))
        if a=='turn':
            require(any(p.get('role')=='think' and n.get('role')=='feel' and abs(n['at']-start)<=r['tolerance'] for p,n in pairs))
        else:
            lo,hi=r['gap']
            sfx=studio.expand(e).get('sfx',[])
            def bridged(p,n):
                end=p['at']+p['out']-p['in']
                return (start<=n['at']<start+duration and lo<=round(n['at']-end,3)<=hi and
                        (any(end-lo<=s['at']<n['at'] for s in sfx) or (start<=n['at']-lo and audible())))
            require(any(bridged(p,n) for p,n in pairs))
    else: raise ValueError('僅供提案 '+r['id'])
    return dict(formula=r['id'],clip=i,start_frame=round(start*e.get('fps',30)),why=r['goal'],techniques=r['techniques'])

def check():
    recipes=read(K/'formulas.json')
    def passes(key,second_at,sfx=(),roles=('think','feel')):
        e=dict(type='S',clips=[dict(src='a.jpg',**{'in':0,'out':5}),dict(src='b.jpg',mute=True,**{'in':0,'out':5})],sfx=list(sfx),
               music_cues=[{'at':1,'in':0,'out':4,'role':roles[0]},{'at':second_at,'in':0,'out':4,'role':roles[1]}])
        try:return bool(compose(e,recipes[key],1,{}))
        except ValueError:return False
    hit=[dict(src='hit.wav',at=5)]
    assert passes('music_handoff',6,hit)
    assert not passes('music_handoff',6)          # 空檔沒有聲音
    assert not passes('music_handoff',5,hit)      # 直接硬接
    assert not passes('music_handoff',9.5,hit)    # 空太久
    assert passes('think_feel',5.4)
    assert not passes('think_feel',6)             # 沒對到轉折
    assert not passes('think_feel',5,roles=('feel','think'))
    print('emotion check ok')
if __name__=='__main__':
    compile_graph()
    check()
