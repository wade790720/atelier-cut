"""Compile Atelier Cut reference notes, timelines and recipes. Run from any directory."""
import re, csv, sys
from pathlib import Path
from difflib import SequenceMatcher
from collections import Counter
from pypdf import PdfReader

_ENGINE = str(Path(__file__).resolve().parent)
_TOOLS = str(Path(__file__).resolve().parents[1])
for _p in (_ENGINE, _TOOLS):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from measure_media import PRIVATE,REF,K,read,write
from studio import COMPONENTS,expand

# id, unit, evidence pattern. Text hits are hints, not measured values.
FIELDS = """
duration s 時長|秒|鏡長|停留
cut s 剪接|切點|剪點|切換|快切|分割
speed ratio 變速|慢動作|速度|加速|慢放
freeze s 定格|凍結
delay s 延遲|先出|提前|晚進
phase s 卡點|節拍|踩點|打點
position xy 位置|置中|移動|位移|對齊|平移
scale ratio 大小|放大|縮小|縮放|比例
angle deg 旋轉|角度
motion delta 運動|運鏡|動作|移動|推進
crop rect 裁切|裁剪|裁掉|裁成|硬裁
aspect ratio 橫式|直式|比例|畫幅
fps Hz 幀率|fps|格率
luma code 明暗|曝光|亮度|高光|陰影|光線
contrast code 對比|反差|對比度
rgb RGB 色彩|顏色|調色|變色|色調|黑白|彩色
saturation ratio 飽和
temperature K 色溫|冷色|暖色
lut preset LUT|濾鏡|預設
opacity ratio 透明|淡入|淡出|漸顯
layer index 畫中畫|疊加|圖層|層級|複製|分屏|疊底
mask region 蒙版|遮罩|摳圖|摳像|輪廓
feather px 羽化
blend enum 混合|濾色|疊底
blur px 模糊|景深
keyframe s 關鍵幀|動畫
flash s 閃白|閃光|閃屏
transition enum 轉場|過渡|銜接
gain dB 音量|壓低|靜音|降音|分貝
ambience dB 現場聲|環境聲|原聲|原音
effect asset 音效|聲效
music cue 配樂|音樂|旋律|歌曲
phrase s 樂句|段落|節奏|副歌
text string 文字|字幕|片名|字卡|標題|歌詞
font face 字型|字體|字重
stroke px 描邊|邊框
subject label 主體|主角|人物|角色
action interval 事件|動作|瞬間|發生|反應
scene label 場景|地點|章節|場地
expression label 表情|視線|眼神|笑容
story label 敘事|故事|情節|伏筆|開場|結尾
privacy flag 個資|隱私
"""
OPS=dict(sequence='依序銜接',parallel='同時疊加',offset='錯開起點',subtract='減少刺激',
         repeat='複用結構',contrast='前後對比',ramp='逐次改變',sync='對齊事件',
         echo='重現線索',match='依共同特徵配對',protect='保留完整事件',reveal='逐步揭露')
ATOMS={k:dict(unit=u,pattern=p,kind='annotation' if u in ('label','interval','flag') else
              'measurement' if k in ('motion','luma','contrast','rgb','fps','aspect') else 'control')
       for k,u,p in (s.split() for s in FIELDS.strip().splitlines())}
FAMILIES={
'T1':'text scale blend reveal ramp','T2':'subject mask layer parallel','T3':'text mask keyframe reveal',
'T4':'transition motion story sequence','F1':'freeze subject text parallel','F2':'freeze phase rgb sync contrast',
'B1':'duration cut flash repeat','B2':'phase music cut sync','B3':'position layer keyframe repeat',
'B4':'layer position crop parallel','S1':'speed phase ramp','X1':'transition cut sequence',
'O1':'blend layer opacity parallel','O2':'music text phase sync','P1':'subject mask layer parallel','K0':'cut duration sequence'}
COMP={'hollow_title':'text scale blend reveal ramp','brake':'gain delay subtract','sound_first':'ambience opacity offset','jcut':'ambience gain delay offset','flash_beat':'flash effect sync',
      'chapter':'scene text sequence','quote_line':'text duration parallel','intro_card':'subject text parallel',
      'quick_cuts':'duration cut repeat'}
RULES='scene story|cut duration|opacity delay|ambience music|cut duration|speed fps|phrase music|music gain|rgb lut|aspect crop|position scale|layer duration|luma rgb|font text|privacy subject|cut gain|duration|motion scene|action cut|subject position|subject duration|scene text|ambience gain|scene ambience|phase cut|text layer'.split('|')
CASES=[
 ('學習影片01','以圖解拆開主題、沉浸與節奏，再回到例片','story phrase sequence',[150.5,279.5,408.5]),
 ('學習影片02','口播特寫之間插入生活畫面再回到說話者','subject scene echo',[5.01,15.02,25.03,35.04]),
 ('何仙姑','眼神特寫與手勢交替，再拉開到背影','expression action contrast',[19.87,25.87,34.77]),
 ('死神科普','並列黑白分鏡後切換飽和彩色示例','layer rgb contrast',[133.55,192.15,250.17])]
def terms(s):
    return [a for a,v in ATOMS.items() if re.search(v['pattern'],s,re.I)]
def spec(s):
    return dict(atoms=[x for x in s.split() if x in ATOMS],operators=[x for x in s.split() if x in OPS])
def sections(s):
    return {m[1]:m[2].strip() for m in re.finditer(r'^## (.+?)\n([\s\S]*?)(?=^## |\Z)',s,re.M)}

def align(steps, speech):
    """Map corrected text back to the original word intervals. Leave weak matches unset."""
    def clean(text):
        return ''.join(re.findall(r'\w',text.lower()))
    spans=[]
    transcript=[]
    for seg in speech:
        for word in seg.get('words',[]):
            token=clean(word.get('word',word.get('text','')))
            transcript.append(token)
            spans.extend([(word['start'],word['end'])]*len(token))
    query=[clean(s['text']) for s in steps]
    match=SequenceMatcher(None,''.join(query),''.join(transcript),autojunk=False)
    positions={i+k:j+k for i,j,n in match.get_matching_blocks() if n>=3 for k in range(n)}
    offset=0
    for s,q in zip(steps,query):
        hits=[positions[i] for i in range(offset,offset+len(q)) if i in positions]
        offset+=len(q)
        if len(hits)>=6 and len(hits)>=.55*len(q):
            s['speech_hint']=[spans[hits[0]][0],spans[hits[-1]][1]]
            s['matched_fraction']=round(len(hits)/len(q),3)
def index_files():
    files={}
    for p in sorted(REF.rglob('*')):
        if not p.is_file() or PRIVATE in p.parts: continue
        key=p.relative_to(REF).as_posix()
        row=files[key]=dict(bytes=p.stat().st_size)
        ext=p.suffix.lower()
        if ext=='.pdf':
            pages=[page.extract_text() for page in PdfReader(str(p)).pages]
            write(K/'paper.json',pages)
            row['pages']=len(pages)
        elif ext=='.csv':
            row['aliases']=list(csv.reader(p.read_text(encoding='utf-8-sig').splitlines()))[1:]
        elif ext in ('.txt','.srt','.html','.md'):
            row['lines']=len(p.read_text(encoding='utf-8-sig').splitlines())
        elif ext=='.json':
            row['entries']=len(read(p))
    write(K/'sources.json',files)
    return files

def build():
    files=index_files()
    cards={}
    def add(id,title,path,fields,**kw):
        assert id not in cards and path in files,(id,path)
        cards[id]=dict(name=title,source=path,**spec(fields),**kw)
    def note(key):return (REF/key).read_text(encoding='utf-8-sig')
    rule='剪輯守則.md'
    for rid,title,body in re.findall(r'^### (R\d+) (.+?)\n([\s\S]*?)(?=^##|\Z)',note(rule),re.M):
        idx=int(rid[1:])-1
        fields=RULES[idx] if idx<len(RULES) else ' '.join(terms(title+body))
        add(rid,title,rule,fields,body=body.strip(),mode='rule')
    for k,(_,title,rules,when,params) in COMPONENTS.items():
        path=f'components/{k}/work/edit.json'
        demo=read(REF/path)
        expanded=expand(demo)
        add(k,title,path,COMP.get(k,' '.join(terms(title+when+params))),mode='component',rules=re.findall('R[0-9]+',rules),
            when=when,parameters=params,example=demo,expanded=expanded)
    overview='editing/剪映特效/_技法總覽.md'
    for heading,body in sections(note(overview)).items():
        code=heading.split()[0]
        if code in FAMILIES:
            add(code,heading,overview,FAMILIES[code],mode='family',body=body,variants=[])
    write(K/'overview.json',sections(note(overview)))
    for key in files:
        if not key.endswith('.md') or not key.startswith(('editing/','music/','characters/','storytelling/')) or key==overview:continue
        s=note(key)
        name=key.split('/')[-1][:-3]
        family=re.search('母技法：([A-Z][0-9])',s)
        case=next((x for x in CASES if name.startswith(x[0])),None)
        if family:
            f=family[1]
            steps=[dict(text=line,mentions=terms(line)) for line in re.findall(r'^\d+[.、] *(.*)',s,re.M)]
            summary=sections(s).get('一句話','')
            add('fx/'+name,name,key,FAMILIES[f],mode='instruction' if steps else 'demonstration',
                family=f,steps=steps,notes=sections(s),observed_terms=terms(summary))
            cards[f]['variants'].append('fx/'+name)
        elif case:
            add('case/'+name,case[1],key,case[2],mode='sampled',seconds=case[3])
        else:
            for i,(h,b) in enumerate(sections(s).items()):
                add(f'note/{name}/{i}',h,key,' '.join(terms(h+b)),mode='evidence',body=b)
    timelines={}
    for key in files:
        if not key.endswith('_analyze.json'):continue
        base=key[:-13]
        note_base=base.replace('/_meta/','/')
        stats=read(REF/key)
        speech=read(REF/(base+'.json'))
        fx=cards.get('fx/'+note_base.split('/')[-1])
        if fx and fx['steps']:align(fx['steps'],speech)
        cuts=stats['cut_times']
        timelines[note_base]=dict(stats=stats,segments=[dict(start=x['start'],end=x['end'],text=x['text'],
            mentions=terms(x['text']),cuts=[t for t in cuts if x['start']<=t<x['end']]) for x in speech],
            cards=[id for id,c in cards.items() if c['source']==note_base+'.md'])
    write(K/'timelines.json',timelines)
    write(K/'atoms.json',ATOMS)
    write(K/'operators.json',OPS)
    write(K/'techniques.json',cards)
    print(len(files),len(timelines),Counter(c['mode'] for c in cards.values()))
    print('missing summaries',[k for k,c in cards.items() if c.get('steps')==[] and not c['notes'].get('一句話')])
    print('unlinked',[k for k,c in timelines.items() if not c['cards']])
if __name__=='__main__':build()

