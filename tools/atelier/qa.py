"""Quality assurance: lint rules, contact sheets, self-review, and proposal-based retrospectives."""
import datetime
import subprocess
import sys
from io import BytesIO
from pathlib import Path

from .audio import loudness
from .common import IMAGE, ROOT, SPEC, _media_info, duration, find_font, probe, resolve, run, version_suffix, workdir
from .components import load_edit


def _l04(e, tl):  # R10
    return [
        f"{t0:.1f}s {fs[0].name}：直式成片裡的橫式照片被硬裁，改用 stack 或 \"fit\": \"blur\""
        for c, t0, d, fs in tl
        if e["type"] == "S" and "stack" not in c and not c.get("fit")
        and fs[0].suffix.lower() in IMAGE and (i := _media_info(fs[0]))["w"] > i["h"]
    ]


def _l07(e, tl):  # R05；最後一段是片尾留白（配片尾字卡），不算
    lim = 6 if e["type"] == "S" else 15
    return [f"{t0:.1f}s {fs[0].name}：單一鏡頭 {d:.1f} 秒，超過 {lim} 秒" for c, t0, d, fs in tl[:-1] if d > lim]


def _l08(e, tl):  # R13
    return [
        f"{t0:.1f}s {fs[0].name}：HDR 素材，直接轉檔會偏灰"
        for c, t0, d, fs in tl
        if fs[0].suffix.lower() not in IMAGE and _media_info(fs[0])["hdr"]
    ]


def _l09(e, tl):  # R06
    return [
        f"{t0:.1f}s {fs[0].name}：放慢到 {c['speed']} 倍，但素材只有 {_media_info(fs[0])['fps']:.0f}fps，會卡"
        for c, t0, d, fs in tl
        if c.get("speed", 1) < 0.5 and fs[0].suffix.lower() not in IMAGE and _media_info(fs[0])["fps"] < 100
    ]


def ref_rows(e, total):
    """參考片使用紀錄：逐筆核對 edit.json 的 refs。回傳 [(筆記, 技巧, 理由, 秒數或略過原因, 問題)]。"""
    base, rows = (ROOT / "references").resolve(), []
    for r in e.get("refs", []):
        note, quote, at = r.get("note", ""), "".join(r.get("quote", "").split()), r.get("at", [])
        at = at if isinstance(at, list) else [at]
        f, bad = (base / note).resolve(), []
        if f.suffix != ".md" or not f.is_relative_to(base) or "_private" in f.parts or not f.is_file():
            bad.append("找不到筆記")
        elif len(quote) < 8 or quote not in "".join(f.read_text(encoding="utf-8-sig").split()):
            bad.append("quote 要照抄筆記原文，至少 8 個字")
        if not r.get("skill") or not r.get("why"):
            bad.append("缺 skill 或 why")
        if not at and not r.get("skipped"):
            bad.append("還沒標 at 秒數，也沒寫 skipped 原因")
        if any(not isinstance(t, (int, float)) or not 0 <= t < total for t in at):
            bad.append(f"at 不在片長 {total:.1f} 秒內")
        where = "、".join(f"{t}s" for t in at) or f"沒用：{r.get('skipped', '')}"
        rows.append((note, r.get("skill", ""), r.get("why", ""), where, "；".join(bad)))
    return rows


def _l12(e, tl):
    if not e.get("refs"):
        return ["沒有 refs，看不出這支片用了哪些參考片技巧"]
    return [f"{n or '（沒寫 note）'}：{bad}" for n, *_, bad in ref_rows(e, sum(d for _, _, d, _ in tl)) if bad]


LINT_RULES = [
    ("L01", "R04 音樂不要先出", lambda e, tl: ["配樂在 1 秒內就進場，開場先讓現場聲出來"]
        if (e.get("music") and e.get("music_start", 0) < 1)
        or (e.get("music_cues") and min(c["at"] for c in e["music_cues"]) < 1) else []),
    ("L02", "R08 結尾不要硬切", lambda e, tl: ["沒有 music_tail，片尾音樂會被直接截斷"]
        if e.get("music") and not e.get("music_tail") else []),
    ("L03", "R14 字卡要有設計感", lambda e, tl: ["只有 srt 沒有 titles：片名、章節要用 titles 字卡，不要用字幕代替"]
        if e.get("srt") and not e.get("titles") and not e.get("talking") else []),
    ("L04", "R10 橫式照片不硬裁", _l04),
    ("L05", "R09 先統一調色", lambda e, tl: [f"{len({fs[0] for *_, fs in tl})} 個不同素材，沒開 scene_grade 或 match_color"]
        if len({fs[0] for *_, fs in tl}) >= 8 and not (e.get("match_color") or e.get("scene_grade")) else []),
    ("L06", "R03 開場要順著進", lambda e, tl: ["前 3 秒沒有字卡也沒有淡入，開場可能太硬"]
        if not any(t["start"] < 3 for t in e.get("titles", []))
        and not (tl and (tl[0][0].get("fade_in") or tl[0][0].get("vfade_in"))) else []),
    ("L07", "R05 前慢後快", _l07),
    ("L08", "R13 HDR 素材先處理", _l08),
    ("L09", "R06 慢動作只用高幀率", _l09),
    ("L10", "R17 短片長度", lambda e, tl: [f"總長 {sum(d for *_, d, _ in tl):.0f} 秒，S 類型超過 180 秒"]
        if e["type"] == "S" and sum(d for *_, d, _ in tl) > 180 else []),
    ("L11", "R19 選段先看縮圖表", lambda e, tl: sorted({
        f"{fs[0].name}：沒看過縮圖表，先跑 contact 再選入點" for c, t0, d, fs in tl
        if "stack" not in c and fs[0].suffix.lower() not in IMAGE
        and not (workdir(fs[0]) / "contact" / f"{fs[0].stem}.jpg").exists()
    })),
    ("L12", "參考片使用紀錄", _l12),
]



def validate_edit_schema(e, project=None):
    """在進入 FFmpeg 渲染前驗證 edit.json 基本結構、數值區間與素材路徑。回傳錯誤訊息清單。"""
    errs = []
    if not isinstance(e, dict):
        return ["edit.json 頂層必須是 JSON 物件"]
    if e.get("type") not in ("S", "L"):
        errs.append(f"type 必須是 'S' 或 'L'（目前：{e.get('type')!r}）")
    clips = e.get("clips")
    if not isinstance(clips, list) or not clips:
        errs.append("clips 必須是非空陣列")
    else:
        for i, c in enumerate(clips):
            if not isinstance(c, dict):
                errs.append(f"clips[{i}] 必須是物件")
                continue
            if "src" not in c and "stack" not in c:
                errs.append(f"clips[{i}] 缺少 src 或 stack")
            if "in" not in c or "out" not in c:
                errs.append(f"clips[{i}] 缺少 in 或 out")
            elif not (isinstance(c["in"], (int, float)) and isinstance(c["out"], (int, float))) or c["out"] <= c["in"]:
                errs.append(f"clips[{i}] 時間區間無效：in={c.get('in')}, out={c.get('out')}")
            spd = c.get("speed", 1)
            if not isinstance(spd, (int, float)) or spd <= 0:
                errs.append(f"clips[{i}] speed 必須 > 0（目前：{spd!r}）")
            wipe = c.get("wipe_in", 0)
            if not isinstance(wipe, (int, float)) or wipe < 0:
                errs.append(f"clips[{i}] wipe_in 必須是秒數（目前：{wipe!r}）")
            elif wipe and i == 0:
                errs.append("clips[0] 是第一段，前面沒有畫面，不能用 wipe_in")
            elif wipe and not errs and wipe > (c["out"] - c["in"]) / spd:
                errs.append(f"clips[{i}] wipe_in {wipe} 秒比這一段還長")
            if project is not None:
                for s in c.get("stack", [c.get("src")]):
                    if isinstance(s, str) and not resolve(s, project).exists():
                        errs.append(f"clips[{i}] 找不到素材檔：{s}")
    for i, t in enumerate(e.get("titles", [])):
        if not isinstance(t, dict) or "start" not in t or "end" not in t:
            errs.append(f"titles[{i}] 缺少 start 或 end")
        elif t["end"] <= t["start"]:
            errs.append(f"titles[{i}] 時間區間無效：start={t.get('start')}, end={t.get('end')}")
    for i, o in enumerate(e.get("overlays", [])):
        if not isinstance(o, dict) or "comp" not in o or "start" not in o or "end" not in o:
            errs.append(f"overlays[{i}] 缺少 comp / start / end")
        elif o["end"] <= o["start"]:
            errs.append(f"overlays[{i}] 時間區間無效：start={o.get('start')}, end={o.get('end')}")
    for i, ab in enumerate(e.get("ambience", [])):
        if not isinstance(ab, dict) or not isinstance(ab.get("src"), str):
            errs.append(f"ambience[{i}] 缺少 src")
            continue
        bad = [k for k in ("at", "in", "out", "dur") if k in ab and not isinstance(ab[k], (int, float))]
        if bad:
            errs.append(f"ambience[{i}] 必須是數字：{', '.join(bad)}")
            continue
        start = ab.get("in", 0)
        if ab.get("at", 0) < 0 or start < 0 or ab.get("dur", 1) <= 0 or ab.get("out", start + 1) <= start:
            errs.append(f"ambience[{i}] 時間區間無效：at / in 不能是負數，dur 要大於 0，out 要大於 in")
        if project is not None:
            f = resolve(ab["src"], project)
            if not f.exists():
                errs.append(f"ambience[{i}] 找不到素材檔：{ab['src']}")
            elif start >= duration(f):
                errs.append(f"ambience[{i}] in={start} 超過素材長度")
    return errs


def timeline(e, project):
    tl, t = [], 0.0
    for c in e["clips"]:
        d = (c["out"] - c["in"]) / c.get("speed", 1)
        tl.append((c, t, d, [resolve(s, project) for s in c.get("stack", [c.get("src")])]))
        t += d
    return tl


def lint(edit):
    """回傳 [(規則, 守則, 問題)]。edit.json 的 "lint_ignore": {"L07": "理由"} 可略過刻意打破的規則。"""
    e = load_edit(edit)
    project = edit.parent.parent
    schema_errs = validate_edit_schema(e, project=project)
    if schema_errs:
        return [("SCHEMA", "edit.json 結構檢查", m) for m in schema_errs]
    tl, skip = timeline(e, project), set(e.get("lint_ignore", []))
    return [(rid, ref, m) for rid, ref, fn in LINT_RULES if rid not in skip for m in fn(e, tl)]


def cmd_lint(a):
    found = lint(Path(a.edit).resolve())
    for rid, ref, m in found:
        print(f"{rid}（{ref}）{m}")
    print(f"lint：{len(found)} 個提醒" if found else "lint：全部通過")
    return found


def scan_frames(frames, fps):
    """frames：(格數, 高, 寬) 灰階縮圖。回傳 [(秒, 問題)]：閃一下的黑格、閃一下的異格、連續閃爍。"""
    import numpy as np
    f = frames.astype(np.int16)
    luma = f.mean((1, 2))
    diff = lambda a, b: float(np.abs(f[a] - f[b]).mean())
    out, i = [], 1
    while i < len(f) - 1:
        hit = 0
        if diff(i, i - 1) > 12:
            for n in range(1, min(4, len(f) - i)):  # 最多連續 3 格，之後要回到正常
                black = luma[i:i + n].max() < 14 and min(luma[i - 1], luma[i + n]) > 28
                if black or (diff(i + n, i - 1) < 0.3 * diff(i, i - 1) and diff(i + n, i + n - 1) > 12):
                    out.append((i / fps, f"閃過 {n} 格{'黑畫面' if black else '不一樣的畫面'}"))
                    hit = n
                    break
        i += hit + 1
    d = np.diff(luma)
    flips = (d[1:] * d[:-1] < 0) & (np.minimum(abs(d[1:]), abs(d[:-1])) > 2)  # 忽亮忽暗：相鄰兩次亮度變化方向相反
    win, spans = max(4, round(fps / 2)), []
    for s in range(len(flips) - win + 1):
        if flips[s:s + win].mean() > 0.6:
            if spans and s <= spans[-1][1]:
                spans[-1][1] = s + win
            else:
                spans.append([s, s + win])
    out = [(t, m) for t, m in out if not any(a <= t * fps <= b + 2 for a, b in spans)]  # 閃爍裡的單格不重複列
    return sorted(out + [(a / fps, f"畫面連續閃爍 {(b - a) / fps:.1f} 秒") for a, b in spans])


def scan_audio(y, sr, quiet=()):
    """y：單聲道波形。回傳 [(秒, 問題)]：中間突然斷掉、音量突然跳很多。quiet 是刻意壓低的時段 [(起, 迄)]。"""
    import numpy as np
    hop = sr // 50
    n = len(y) // hop
    db = 20 * np.log10(np.sqrt((y[:n * hop].reshape(n, hop) ** 2).mean(1)) + 1e-6)
    skip = lambda t: any(a - 0.5 <= t <= b + 0.5 for a, b in quiet)
    out, i = [], 1
    while i < n:
        if db[i] < -65 and db[i - 1] > -45:
            j = i
            while j < n and db[j] < -65:
                j += 1
            if j < n and j - i <= 50 and db[j:j + 3].max() > -45 and not skip(i / 50):  # 靜 1 秒以內又回來
                out.append((i / 50, f"聲音斷掉 {(j - i) / 50:.2f} 秒"))
            i = j
        i += 1
    for i in range(50, n - 50, 5):  # 前後各 1 秒的平均音量
        a, b = (10 * np.log10((10 ** (x / 10)).mean()) for x in (db[i - 50:i], db[i:i + 50]))
        if max(a, b) > -40 and abs(b - a) > 18 and not skip(i / 50) and not (out and i / 50 - out[-1][0] < 1.5 and out[-1][1].startswith("音量")):
            out.append((i / 50, f"音量突然{'變大' if b > a else '變小'} {abs(b - a):.0f} dB"))
    return sorted(out)


def scan_video(f, e):
    """成片逐格檢查。只列提醒：刻意的閃白、停頓也可能被列出來，要自己看一眼。"""
    import numpy as np
    fps, sr = _media_info(f)["fps"], 16000
    raw = lambda *args: subprocess.run(["ffmpeg", "-v", "error", "-i", str(f), *args, "-"], capture_output=True, check=True).stdout
    frames = np.frombuffer(raw("-an", "-vf", "scale=36:64:flags=area,format=gray", "-f", "rawvideo"), np.uint8).reshape(-1, 64, 36)
    y = np.frombuffer(raw("-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le"), np.float32)
    return scan_frames(frames, fps) + scan_audio(y, sr, [(d["start"], d["end"]) for d in e.get("ducks", [])])


def _luminance(rgb):
    """sRGB（0–255）換成線性 RGB 和相對亮度。"""
    import numpy as np
    c = rgb / 255
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    return c, c @ [0.2126, 0.7152, 0.0722]


def card_contrast(frame, card):
    """字和字邊背景的對比（WCAG 算法，1 到 21）。frame 是成片一格，card 是同尺寸的 RGBA 字卡。
    成片那個位置不是這張字卡時（例如在 DaVinci 改過排版）回傳 None。"""
    import numpy as np
    from PIL import ImageFilter
    ink = card.getchannel("A").point(lambda v: 255 * (v > 200))
    grow = lambda n: np.asarray(ink.filter(ImageFilter.MaxFilter(n))) > 0
    on = np.asarray(ink) > 0
    text = _luminance(np.asarray(card.convert("RGB"))[on].mean(0))[1]
    if abs(np.median(_luminance(frame[on])[1]) - text) > 0.25:
        return None
    bg = np.percentile(_luminance(frame[grow(15) & ~grow(5)])[1], 80)
    return (max(text, bg) + 0.05) / (min(text, bg) + 0.05)


def green_cast(frame):
    """中性灰區域的 Lab a 值，越負越綠；灰色太少時回傳 None。"""
    import numpy as np
    px = frame[frame.max((1, 2)) > 12].reshape(-1, 3)  # 不算上下黑邊
    xyz = _luminance(px)[0] @ np.array([[0.4124, 0.2126, 0.0193], [0.3576, 0.7152, 0.1192], [0.1805, 0.0722, 0.9505]])
    xyz /= [0.9505, 1, 1.089]
    g = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    L, a, b = 116 * g[:, 1] - 16, 500 * (g[:, 0] - g[:, 1]), 200 * (g[:, 1] - g[:, 2])
    gray = (np.hypot(a, b) < 14) & (L > 25) & (L < 92)
    return float(a[gray].mean()) if len(gray) and gray.mean() > 0.03 else None


CARD_MIN = 2.2
GREEN_MAX = -5.5  # shortcut: 只用 2026 Recap 的 78 顆鏡頭定出來，下一支片有誤報或漏抓就重調


def scan_look(f, e, tl):
    """回傳 (看不清的字卡, 偏綠的鏡頭, 沒檢查的字卡數)，前兩個是 [(秒, 問題)]。"""
    import tempfile
    from concurrent.futures import ThreadPoolExecutor
    import numpy as np
    from PIL import Image
    from .titles import TITLE_STYLES, make_title
    w, h = SPEC[e["type"]]
    last = duration(f) - 0.1

    def grab(t, w, h):
        raw = subprocess.run(
            ["ffmpeg", "-v", "error", "-threads", "2", "-ss", f"{min(t, last):.3f}", "-i", str(f), "-frames:v", "1",
             "-vf", f"scale={w}:{h}", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.uint8).reshape(h, w, 3)

    def check_card(t):
        with tempfile.TemporaryDirectory() as td:
            make_title(t, w, h, png := Path(td) / "card.png")
            card = Image.open(png).convert("RGBA")
        at = [t["start"] + (t["end"] - t["start"]) * k for k in (0.4, 0.55, 0.7)]
        return min(((r, s) for s in at if (r := card_contrast(grab(s, w, h), card)) is not None), default=None)

    titles = e.get("titles", [])
    cards = [t for t in titles if t.get("style", "line") in TITLE_STYLES]
    with ThreadPoolExecutor(6) as pool:
        ratios = list(pool.map(check_card, cards))
        casts = list(pool.map(lambda c: green_cast(grab(c[1] + c[2] * 0.55, w // 4, h // 4)), tl))
    seen = [(t["text"], *rs) for t, rs in zip(cards, ratios) if rs]
    dim = [(s, f"「{text}」和背景太接近，對比 {r:.1f}（低於 {CARD_MIN} 要看一下）") for text, r, s in seen if r < CARD_MIN]
    green = [(t0, f"{fs[0].name} 偏綠或偏青") for (_, t0, _, fs), a in zip(tl, casts) if a is not None and a < GREEN_MAX]
    return dim, green, len(titles) - len(seen)


def recipe_rows(edit):
    """情緒配方檢查。知識庫沒建或缺套件時回傳原因，不擋 render。"""
    try:
        from engine.emotion import report
        return report(edit), None
    except (ImportError, FileNotFoundError, AssertionError) as err:  # AssertionError：素材被移走
        return [], f"沒檢查（{err}）。先跑 python -X utf8 tools/engine/emotion_catalog.py 建立知識庫"


def recipe_md(rows, why):
    if why:
        return [f"- {why}"]
    live = [r for r in rows if r[2] != "只供提案"]
    return [
        "條件成立只代表結構符合，不代表觀眾真的有感覺。參考片是配方的出處，不是這支片用過的紀錄。", "",
        "| 配方 | 想要的效果 | 狀態 | 位置或缺的條件 | 參考片 |", "| --- | --- | --- | --- | --- |",
        *[f"| `{i}` | {goal} | {status} | {detail} | {'、'.join(refs) or '無'} |" for i, goal, status, detail, refs in live], "",
        "- 只供提案、工具還不能檢查：" + "、".join(f"`{r[0]}`（{r[1]}）" for r in rows if r[2] == "只供提案"),
    ]


def cmd_recipes(a):
    """列出這份剪輯成立、可以加、還沒成立的情緒配方。只讀，不改 edit.json。"""
    print("\n".join(recipe_md(*recipe_rows(Path(a.edit).resolve()))))


def cmd_contact(a):
    """每支素材依 --step 秒抽一格、標上秒數，排成縮圖表。挑片段時先看這張，選動作發生的那一刻。"""
    from PIL import Image, ImageDraw, ImageFont
    fs = [Path(f) for f in a.inputs]
    out = Path(a.out) if a.out else workdir(fs[0]) / "contact"
    out.mkdir(parents=True, exist_ok=True)
    font, th, cols = ImageFont.truetype(find_font("msjh.ttc"), 20), 220, 10
    for f in fs:
        if f.suffix.lower() in IMAGE:
            continue
        d = duration(f)
        step = a.step or max(d / 20, 0.5)
        cells = []
        for t in [i * step for i in range(int(d / step) + 1) if i * step < d - 0.05]:
            r = subprocess.run(
                ["ffmpeg", "-v", "error", "-ss", f"{t}", "-i", str(f), "-frames:v", "1",
                 "-vf", f"scale=-2:{th}", "-f", "image2pipe", "-vcodec", "png", "-"],
                capture_output=True,
            )
            if r.stdout:
                cells.append((Image.open(BytesIO(r.stdout)).convert("RGB"), f"{t:.1f}"))
        cw = max(c.width for c, _ in cells)
        sheet = Image.new("RGB", (cw * min(cols, len(cells)), (th + 26) * -(-len(cells) // cols)), "black")
        draw = ImageDraw.Draw(sheet)
        for i, (im, label) in enumerate(cells):
            x, y = i % cols * cw, i // cols * (th + 26)
            sheet.paste(im, (x, y))
            draw.text((x + 4, y + th), label, font=font, fill="yellow")
        sheet.save(out / f"{f.stem}.jpg", quality=82)
        print(f"{out / (f.stem + '.jpg')}（{len(cells)} 格，每格 {step:.1f} 秒）")


def faststart(f):
    """MP4 的索引（moov）排在影音資料（mdat）前面，才能邊載邊播。"""
    with open(f, "rb") as fh:
        while len(head := fh.read(8)) == 8:
            size, kind = int.from_bytes(head[:4], "big"), head[4:]
            if kind in (b"moov", b"mdat"):
                return kind == b"moov"
            if size == 1:  # 超過 4 GB 的區塊，真正的大小寫在後面 8 bytes
                size = int.from_bytes(fh.read(8), "big") - 8
            if size < 8:
                return False
            fh.seek(size - 8, 1)
    return False


def gate_rows(f, kind):
    info = probe(f)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), {})
    au = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    color = [v.get(k, "沒標") for k in ("pix_fmt", "color_range", "color_space", "color_primaries", "color_transfer")]
    size, mbps = (v.get("width"), v.get("height")), float(info["format"]["bit_rate"]) / 1e6
    lufs, peak = loudness(f) if au else (float("-inf"), float("-inf"))
    silent = lufs <= -70  # EBU R128 的靜音門檻
    fast = faststart(f)
    return [
        ("色彩", color == ["yuv420p", "tv", "bt709", "bt709", "bt709"], f"{','.join(color)}（目標 yuv420p、tv，其餘 bt709）"),
        ("畫面", size == SPEC[kind] and v.get("codec_name") == "h264",
         f"{size[0]}×{size[1]} {v.get('codec_name')}（目標 {SPEC[kind][0]}×{SPEC[kind][1]} h264）"),
        ("位元率", mbps <= 20, f"{mbps:.1f} Mbps（目標 20 以下）" + ("；偏低，看一下有沒有糊掉" if mbps < 5 else "")),
        ("音量", silent or -16 <= lufs <= -14, "整支沒有聲音，確認是不是刻意的" if silent else f"{lufs:.1f} LUFS（目標 -16 到 -14）"),
        ("峰值", peak <= -1, f"{peak:.1f} dBFS（目標 -1 以下）"),
        ("聲音與播放", bool(au) and au["codec_name"] == "aac" and fast,
         f"{au['codec_name'] if au else '沒有音軌'}、{'可以' if fast else '不能'}邊載邊播（目標 aac、可以）"),
    ]


def gate(f, kind):
    rows = gate_rows(f, kind)
    for n, ok, v in rows:
        print(f"{'✓' if ok else '✗'} {n}：{v}")
    return all(ok for _, ok, _ in rows)


def cmd_gate(a):
    f = Path(a.video).resolve()
    if not f.is_file():
        sys.exit(f"找不到影片：{f}")
    if not gate(f, a.type):
        sys.exit("沒過關，修好 ✗ 的項目再上傳")
    print("過關：格式和音量都對。畫面好不好看、字清不清楚，還是要自己看")


def cmd_review(a):
    """成片自我驗收：縮圖總覽、音量、節奏、守則檢查，寫成 work/review.md。"""
    edit = Path(a.edit).resolve()
    work = edit.parent
    e = load_edit(edit)
    final = Path(a.video) if a.video else work.parent / "out" / f"final_{e['type']}{version_suffix(e.get('version'))}.mp4"
    if not final.exists():
        final = work / "render.mp4"
    total = duration(final)
    sheet = work / "review_sheet.jpg"  # 每 total/24 秒抽一格，排成 6×4，一眼看完整支片的色調和構圖
    run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", final, "-vf",
        f"fps=24/{total:.2f},scale=270:-2,tile=6x4:padding=4", "-frames:v", "1", sheet,
    ])
    bad = scan_video(final, e)
    tl = timeline(e, work.parent)
    dim, green, unchecked = scan_look(final, e, tl)
    per_min = [sum(1 for _, t0, *_ in tl if m * 60 <= t0 < (m + 1) * 60) for m in range(int(total // 60) + 1)]
    found = lint(edit)
    ignored = e.get("lint_ignore", {})
    broken = [f"- {rid}：{(ignored.get(rid) if isinstance(ignored, dict) else '') or '**還沒寫理由**'}" for rid in ignored]
    recipes, why = recipe_rows(edit)
    checks = [
        *gate_rows(final, e["type"]),
        ("長度", e["type"] == "L" or total <= 180, f"{total:.1f} 秒"),
        ("壞格", not bad, f"{len(bad)} 個地方要看一眼"),
        ("字卡", not dim, f"{len(dim)} 張可能看不清" + (f"；{unchecked} 張沒檢查" if unchecked else "")),
        ("偏綠", not green, f"{len(green)} 顆鏡頭要看一眼"),
        ("守則", not found, f"{len(found)} 個 lint 提醒"),
    ]
    md = [
        f"# 自我驗收：{final.name}", "", f"- 產生時間：{datetime.datetime.now():%Y-%m-%d %H:%M}",
        f"- 縮圖總覽：`{sheet.name}`（每格約 {total / 24:.1f} 秒）", "",
        "| 項目 | 結果 | 數值 |", "| --- | --- | --- |",
        *[f"| {n} | {'通過' if ok else '要修'} | {v} |" for n, ok, v in checks], "",
        f"- 每分鐘片段數：{per_min}（最後一格只算 {total % 60:.0f} 秒；前慢後快的話，後面的數字要比前面大）",
        f"- 片段數 {len(tl)}，平均 {total / len(tl):.1f} 秒", "",
        "## 自動抓壞格", "", "程式只抓得到黑格、閃爍、斷音和音量突跳；刻意的閃白或停頓也可能列進來。爆音要自己聽。", "",
        *([f"- {t:.2f}s：{m}" for t, m in bad] or ["- 無"]), "",
        "## 字卡和偏色", "", "只提醒，不會自動改。字幕、Remotion、鏤空字卡，還有在 DaVinci 改過樣式的字卡沒檢查；刻意的綠色燈光也可能列進來。", "",
        *([f"- {t:.1f}s：{m}" for t, m in dim + green] or ["- 無"]), "",
        "## lint 提醒", "", *([f"- {rid}（{ref}）{m}" for rid, ref, m in found] or ["- 無"]), "",
        "## 刻意打破的守則", "", *(broken or ["- 無"]), "",
        "## 參考片使用紀錄", "", "程式只核對筆記、原文和秒數是真的；技巧用得好不好，請對照秒數看成片。", "",
        "| 參考筆記 | 技巧 | 為什麼用 | 成片位置 | 核對 |", "| --- | --- | --- | --- | --- |",
        *[f"| {n} | {skill} | {reason} | {where} | {bad or '通過'} |" for n, skill, reason, where, bad in ref_rows(e, total)], "",
        "## 情緒配方", "", *recipe_md(recipes, why), "",
        "## 人眼檢查（看縮圖總覽後填）", "",
        "- [ ] R01 一句話說得出故事線", "- [ ] R03 開場順，沒有硬切", "- [ ] R09 色調像同一卷底片",
        "- [ ] R12 特效節制、黑邊只在頭尾", "- [ ] R15 沒有個資、猜測的文案已標明",
        "- [ ] R18 相鄰鏡頭接得上，同一件事照先後", "- [ ] R19 每段都是動作發生的那一刻",
        "- [ ] R20 人物照片主體置中", "- [ ] R21 同一主角沒有重複", "- [ ] R22 章節名是具體地點和事件", "",
    ]
    out = work / "review.md"
    out.write_text("\n".join(md), encoding="utf-8")
    for n, ok, v in checks:
        print(f"{'✓' if ok else '✗'} {n}：{v}")
    for t, m in bad + dim + green:
        print(f"  {t:.2f}s {m}")
    print(f"情緒配方：{why}" if why else "情緒配方：" + "、".join(
        f"{s} {n}" for s in ("已成立", "可以加", "要看一下", "未成立", "缺資料") if (n := sum(r[2] == s for r in recipes))))
    print(f"自我驗收：{out}；縮圖總覽：{sheet}")


def cmd_retro(a):
    """專案復盤（提案確認制）：產生 work/復盤.md，含客觀評分與待使用者勾選的升級提案。"""
    edit = Path(a.edit).resolve()
    out = edit.parent / "復盤.md"
    if out.exists():
        print(f"已經有 {out}，不覆蓋")
        return
    found = lint(edit)
    out.write_text("\n".join([
        f"# 復盤：{edit.parent.parent.name}", "", f"- 日期：{datetime.date.today()}", "",
        "## 1. 客觀評分（國際標準 / 100）", "",
        "| 維度 | 分數 | 客觀事實依據 |", "| --- | :---: | --- |",
        "| 排版與美學秩序 | /10 | |",
        "| 色彩與畫面通透 | /10 | |",
        "| 聲音設計與混音 | /10 | |",
        "| 敘事與剪輯節奏 | /10 | |", "",
        "## 2. 使用者回饋", "", "- ", "",
        "## 3. 本次發現的痛點與根因", "",
        "| 痛點 | 技術/流程根因 | 這次怎麼解 | 下次也適用？ |", "| --- | --- | --- | --- |", "|  |  |  |  |", "",
        "## 4. 升級提案（提案確認制：請勾選同意併入的項目）", "",
        "勾選後再由 AI 更新 `references/剪輯守則.md`、`profiles/*.local.md` 或 `tools/atelier/`：", "",
        "- [ ] 提案 1：",
        "- [ ] 提案 2：", "",
        "## 5. 結案時的 lint 狀態", "", *([f"- {rid}（{ref}）{m}" for rid, ref, m in found] or ["- 全部通過"]), "",
    ]), encoding="utf-8")
    print(f"復盤檔（提案確認制）：{out}")
