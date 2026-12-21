"""Rebuild catalog, sample sparse references, and publish a navigable local index."""
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import quote

_ENGINE = str(Path(__file__).resolve().parent)
_TOOLS = str(Path(__file__).resolve().parents[1])
for _p in (_ENGINE, _TOOLS):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from measure_media import K,K_DOCS,REF,WORK,read,write,scan,measure
from build_knowledge import build
from emotion import compile_graph

def catalog():
    scan(REF,K/'media.json',False)
    media=read(K/'media.json')
    for key,row in media.items():
        if row['count']==1 and row['duration']>1:
            dense=measure(REF/key,True)
            dense['sampling']='decoded at >=120 ms intervals'
            write(K/row['metrics'],dense)
            row['count']=len(dense['samples'])
    write(K/'media.json',media)
    publish(media)

def publish(media):
    build()
    compile_graph()
    cards=read(K/'techniques.json')
    timelines=read(K/'timelines.json')
    recipes=read(K/'formulas.json')
    edges=read(K/'relationships.json')
    sources=read(K/'sources.json')
    assert set(media)=={p for p in sources if Path(p).suffix.lower() in ('.jpg','.png','.mp4','.mov')}
    rows=['# Atelier Cut 情緒引擎 v0.1','',
          '先看 [情緒版](../experiments/recap/out/emotion.mp4) 和 [對照版](../experiments/recap/out/control.mp4)。兩版只改了高潮前的配樂處理。','',
          '## 資料覆蓋','',f'{len(sources)} 個參考檔，含 {len(media)} 個影像檔。{len(timelines)} 組逐字稿與切鏡分析，共 {sum(len(t["segments"]) for t in timelines.values())} 個語音區間。', '',
          '逐字稿、字幕與文字檔是同一段語音的不同格式，以 JSON 為時間軸。步驟採校正筆記。抽格、文字命中與共同原子都只能提示關聯，不能證明心理效果。','',
          '## 配方與條件','', '|目的|組合|必要條件|程式能力|','|---|---|---|---|']
    for id,r in recipes.items():
        mode={None:'提案','protect':'檢查事件','accelerate':'檢查遞減','handoff':'檢查換歌','turn':'檢查轉折'}.get(r['action'],'修改剪輯')
        rows.append(f'|{id} · {r["goal"]}|{" ＋ ".join(r["techniques"])}|{r["requires"]}|{mode}|')
    rows+=['','## 元件與守則','']
    for id,c in cards.items():
        if c['mode']=='component':
            rows.append(f'- [{id} · {c["name"]}](../references/components/{id}/out/final_S.mp4) ｜ {c["when"]} ｜ {c["parameters"]}')
    rows+=['','[守則原文](../references/剪輯守則.md)','']
    for id,c in sorted(cards.items()):
        if c['mode']=='rule':rows.append(f'- {id} {c["name"]} ｜ {", ".join(c["atoms"])}')
    rows+=['','## 抽格案例','']
    for n,c in enumerate(c for c in cards.values() if c['mode']=='sampled'):
        source=c['source']
        i=next(i for i,name in enumerate(['學習影片01','學習影片02','何仙姑','死神科普']) if name in source)
        image='data/first.jpg' if not i else f'data/frames{i}.jpg'
        rows.append(f'- [{c["name"]}]({image}) ｜ 約 {c["seconds"]} 秒 ｜ [來源](../references/{quote(source[:-3])}.mp4)')
    rows+=['','## 技法變體與來源','', '可直接點選每支示範及筆記。鏡長取自教學影片本身，不能直接當作示範效果的長度。','']
    for id,c in cards.items():
        if c['mode']!='family':continue
        rows+=['','### '+c['name'],'', ' × '.join(c['atoms'])+' ｜ '+', '.join(c['operators']),'',
               '|教學|內容|依據|平均鏡長|','|---|---|---|---|']
        for member in c['variants']:
            v=cards[member]
            key=v['source'][:-3]
            desc=v['notes']['一句話'].splitlines()[0].replace('|','／')
            count=len(v['steps'])
            status=f'{count} 步' if count else '畫面示範'
            path='../references/'+quote(key)
            rows.append(f'|[{v["name"]}]({path}.mp4)|{desc}|[{status}]({path}.md)|{timelines[key]["stats"]["avg_shot_s"]} s|')
    steps=['# 剪映步驟與旁白對照','','時間連結指向文字吻合的原始旁白，示範畫面可能提早或延後。無可靠對應時保留空白。','']
    for id,c in cards.items():
        if 'family' not in c:continue
        path='../references/'+quote(c['source'][:-3])+'.mp4'
        steps+=['','## '+c['name'],'',c['notes']['一句話'],'']
        for i,s in enumerate(c['steps'],1):
            t=s.get('speech_hint')
            link=f'[{t[0]:.2f}–{t[1]:.2f} s]({path}#t={t[0]},{t[1]}) ' if t else ''
            steps.append(f'{i}. {link}{s["text"]}')
    (K_DOCS/'步驟對照.md').write_text('\n'.join(steps),encoding='utf8')
    rows.insert(2,'[逐支步驟與旁白時間碼](步驟對照.md) ｜ [執行與驗證說明](README.md)\n')
    rows+=['','## 其他研究與教學','']
    for source in sorted({c['source'] for c in cards.values() if c['mode']=='evidence'}):
        rows+=['- ['+Path(source).stem+'](../references/'+quote(source)+') ｜ '+'、'.join(c['name'] for c in cards.values() if c['source']==source)]
    (K_DOCS/'索引.md').write_text('\n'.join(rows),encoding='utf8')
    counts=dict(files=len(sources),media=len(media),timelines=len(timelines),steps=sum(len(c.get('steps',[])) for c in cards.values()),
        atoms=len(read(K/'atoms.json')),operators=len(read(K/'operators.json')),edges=len(edges),formulas=len(recipes),
        types=Counter(c['mode'] for c in cards.values()))
    counts['aligned']=sum('speech_hint' in s for c in cards.values() for s in c.get('steps',[]))
    write(K/'coverage.json',counts)
    print(counts)
if __name__=='__main__':catalog()
