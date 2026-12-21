"""Reusable editing components and edit.json macro expansion."""
import html
import json
from pathlib import Path

from .common import IMAGE, ROOT, SHUTTER


def _flash_beat(c, p):
    return [{**c, "flash": p.get("dur", 0.15)}], [("sfx", {"src": p.get("sound", SHUTTER), "at": 0, "db": p.get("db", -10)})]


def _chapter(c, p):
    at, d = p.get("at", 0.3), p.get("len", 2.3)
    t = {"style": "chapter", "kicker": p.get("kicker"), "text": p["text"], "sub": p.get("sub"), "start": at, "end": at + d}
    return [{**c, "fade_in": p.get("fade_in", 0.5)}], [("titles", {k: v for k, v in t.items() if v is not None})]


def _brake(c, p):
    return [c], [("ducks", {"start": -p.get("dur", 1.2), "end": 0, "db": p.get("db", -30)})]


def _sound_first(c, p):
    return [{**c, "vfade_in": p.get("lead", 1.5), "afade_in": 0.3}], []  # 聲音只淡入 0.3 秒避免爆音


def _jcut(c, p):
    """下一段的聲音提早 lead 秒進來，濾成遠處的空間感。預設借本段原音，入點往前推 lead 秒，聲畫保持同步。"""
    lead = p.get("lead", 1.2)
    src = p.get("src", c["src"])
    if "src" in p:
        at, a_in = -lead, p.get("in", 0)
    else:
        assert Path(src).suffix.lower() not in IMAGE, f"jcut：{src} 是照片沒有聲音，要指定 src"
        a_in = p.get("in", max(0.0, c["in"] - lead))
        at = -(c["in"] - a_in)  # 入點被 0 擋住時 lead 跟著縮，聲畫才不會錯位
    s = {"src": src, "at": at, "in": a_in, "out": p.get("out", c["out"]), "amb": p.get("amb", -28),
         "fi": p.get("fi", max(-at, 0.3)), "fo": p.get("fo", 1.5), "hp": p.get("hp", 120), "lp": p.get("lp", 4800),
         "reverb": True}
    return [c], [("sfx", s)]


def _quick_cuts(c, p):
    each = p.get("each", 0.3)
    srcs = [s if isinstance(s, list) else [s, 0] for s in p["srcs"]]
    clips = [{"src": s, "in": t0, "out": t0 + each, "mute": True} for s, t0 in srcs]
    if not p.get("flash_last", True):
        return clips, []
    last, ev = _flash_beat(clips[-1], {})
    return clips[:-1] + last, [(k, {**d, "at": d["at"] + each * (len(clips) - 1)}) for k, d in ev]


def _remotion(comp, required, at=0.3, length=3):
    """動態圖像元件：交給 tools/remotion 的同名 composition 畫成透明影片，export 時疊上去。"""
    def fn(c, p):
        for k in required:
            assert k in p, f"{comp} 少了必填參數 {k}"
        start, d = p.get("at", at), p.get("len", length)
        props = {k: v for k, v in p.items() if k not in ("at", "len")}
        return [c], [("overlays", {"comp": comp, "props": props, "start": start, "end": start + d})]
    return fn


# 元件 → (函式, 中文名, 守則, 用在哪, 參數)
COMPONENTS = {
    "flash_beat": (_flash_beat, "閃白句點", "R02", "一個段落講完的最後一刀；自拍、合照這種「按快門」的畫面",
                   "dur=0.15 閃白秒數、sound=快門聲、db=-10"),
    "chapter": (_chapter, "章節卡", "R01、R22", "換章的第一刀；地點或時間改變的地方",
                "text（必填）、kicker、sub、at=0.3、len=2.3、fade_in=0.5"),
    "brake": (_brake, "高潮前煞車", "R05、R07", "主高潮那一刀；配樂能量一路往上之後",
              "dur=1.2 靜音秒數、db=-30 壓多低"),
    "sound_first": (_sound_first, "聲音先於畫面", "R04", "開場第一刀、換地點的第一刀；這段要有現場聲（amb）",
                    "lead=1.5 黑畫面秒數"),
    "jcut": (_jcut, "J-Cut 聲音橋", "R04", "換章、換地點的第一刀；這段要有現場聲，或另外指定 src",
             "lead=1.2 提早秒數、src/in/out 預設借本段原音、amb=-28、fi、fo=1.5、hp=120、lp=4800"),
    "quick_cuts": (_quick_cuts, "插幀快切", "R05", "一件事拍了很多張、要壓縮時間；放在段落尾巴，最後一張閃白收",
                   "srcs（必填，檔名或 [檔名, 入點]）、each=0.3、flash_last=true"),
    "intro_card": (_remotion("IntroCard", ["name"]), "角色出場卡（Remotion）", "R14",
                   "人物第一次出現的鏡頭；人物在畫面中上方、左下角要空",
                   "name（必填）、role、note、at=0.3、len=3"),
    "quote_line": (_remotion("QuoteLine", ["text"]), "金句過場（Remotion）", "R14",
                   "段落之間的空鏡、慢鏡頭；一句話總結這一段，12 字以內",
                   "text（必填）、at=0.3、len=3.5"),
    "hollow_title": (_remotion("HollowTitle", ["text"], at=0), "鏤空字開場（Remotion）", "R26",
                     "片頭第一刀、換章第一刀；字是地名或主題 1–4 字，這段畫面要亮、有動態",
                     "text（必填）、at=0、len=3"),
}


def expand(e):
    """展開 clips 裡的 "use"，把元件產生的字卡、音效、壓音樂換成絕對時間，併進 titles / sfx / ducks。"""
    clips, extra, t = [], {"titles": [], "sfx": [], "ducks": [], "overlays": []}, 0.0
    for c in e["clips"]:
        use, out, ev = c.get("use", {}), [{k: v for k, v in c.items() if k != "use"}], []
        for name, props in use.items():
            assert name in COMPONENTS, f"沒有元件 {name}，可用：{', '.join(COMPONENTS)}"
            assert len(out) == 1, f"{name}：quick_cuts 會展開成多段，要放在 use 的最後一個"
            out, more = COMPONENTS[name][0](out[0], props)
            ev += more
        for k, d in ev:
            extra[k].append({**d, **{f: round(d[f] + t, 3) for f in ("at", "start", "end") if f in d}})
        clips += out
        t += sum((x["out"] - x["in"]) / x.get("speed", 1) for x in out)
    e = {**e, "clips": clips}
    for k, v in extra.items():
        if v:
            e[k] = sorted(e.get(k, []) + v, key=lambda d: d.get("at", d.get("start")))
    return e


def load_edit(edit):
    return expand(json.loads(Path(edit).read_text(encoding="utf-8")))


def cmd_components(a):
    """列出元件，並重建元件庫預覽頁 references/components/index.html（每個元件一支範例片）。"""
    lib, cards = ROOT / "references" / "components", []
    for k, (_, name, rule, when, props) in COMPONENTS.items():
        print(f"{k}｜{name}（{rule}）\n  用在：{when}\n  參數：{props}")
        demo = lib / k / "work" / "edit.json"
        uses = [c for c in json.loads(demo.read_text(encoding="utf-8"))["clips"] if "use" in c] if demo.exists() else []
        snippet = html.escape(json.dumps(uses[0]["use"], ensure_ascii=False) if uses else "（還沒有範例）")
        video = f'<video src="{k}/out/final_S.mp4" controls preload="metadata"></video>' if (lib / k / "out" / "final_S.mp4").exists() else ""
        cards.append(
            f'<section>{video}<div><h2>{name}</h2><p class="id">{k}｜守則 {rule}</p>'
            f'<p><b>用在</b>{html.escape(when)}</p><p><b>參數</b>{html.escape(props)}</p><pre>"use": {snippet}</pre></div></section>'
        )
    lib.mkdir(exist_ok=True)
    (lib / "index.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>Atelier Cut 剪輯元件庫</title><style>'
        'body{font-family:"Microsoft JhengHei",sans-serif;background:#111;color:#ddd;max-width:1100px;margin:40px auto;padding:0 20px}'
        'section{display:flex;gap:28px;margin:0 0 40px;padding-bottom:40px;border-bottom:1px solid #333}'
        'video{height:480px;aspect-ratio:9/16;background:#000;border-radius:6px}h2{margin:0;color:#fff}'
        '.id{color:#888;font-family:monospace}b{display:block;color:#aaa;font-size:13px;margin-top:14px}'
        'pre{background:#1c1c1c;padding:12px;border-radius:6px;white-space:pre-wrap}</style>'
        '<h1>Atelier Cut 剪輯元件庫</h1><p>在 edit.json 的 clip 寫 "use"，render 前會展開。新增元件：在 tools/atelier/components.py 的 COMPONENTS 加一行、'
        '在這裡放一支範例，再跑 python tools/studio.py components。</p>' + "".join(cards),
        encoding="utf-8",
    )
    print(lib / "index.html")
