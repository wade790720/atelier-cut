"""Static & animated title card rendering (Pillow) and Remotion overlay bridge."""
import hashlib
import json
import math
import shutil
import subprocess

from .common import REMOTION, ROOT, check_glyphs, find_font, map_text_for_font, run


def _ease_out_cubic(p):
    p = max(0.0, min(1.0, p))
    return 1.0 - (1.0 - p) ** 3


def _ease_in_out_sine(p):
    p = max(0.0, min(1.0, p))
    return 0.5 - 0.5 * math.cos(math.pi * p)


def _shear_rgba(img, shear, cy):
    """以 cy 這條水平線為軸傾斜，字才會留在畫面中間。"""
    from PIL import Image
    if not shear:
        return img
    return img.transform(
        img.size, Image.Transform.AFFINE, (1, shear, -shear * cy, 0, 1, 0), resample=Image.Resampling.BICUBIC
    )


SERIF, SERIF_SUB = "SourceHanSerifTW-SemiBold.otf", "SourceHanSerifTW-Medium.otf"

# 字卡樣式：每行 (字級比例, 字距比例, 字型, 不透明度)；字級以畫面寬度為單位，太長會自動縮小
TITLE_STYLES = {
    "hero": {"y": 0.40, "lines": [(0.19, 0.12, SERIF, 255), (0.037, 0.25, SERIF, 255)], "gap": 0.045},
    "chapter": {
        "y": 0.46,
        "lines": [(0.037, 0.25, SERIF, 255), (0.155, 0.08, SERIF, 255), (0.037, 0.25, SERIF, 255)],
        "gap": 0.035,
    },
    "line": {"y": 0.47, "lines": [(0.096, 0.08, SERIF, 255), (0.037, 0.25, SERIF, 255)], "gap": 0.035},
    "vertical_spine": {"y": 0.40, "lines": [(0.095, 0.12, SERIF, 255), (0.026, 0.15, SERIF_SUB, 255)], "gap": 0.04},
    "stamp": {"x": 0.075, "y": 0.86, "lines": [(0.032, 0.25, SERIF, 255)], "gap": 0},
    "reels_italic": {
        "y": 0.28,
        "shear": 0.175,
        "colors": [(255, 255, 255), (248, 243, 152)],
        "lines": [(0.052, 0.03, "TTZhiHeiF-W4.ttf", 255), (0.078, 0.02, "TTZhiHeiF-W4.ttf", 255)],
        "gap": 0.015,
    },
}


def _rows(t, w, h):
    """排版：回傳每行 {文字, 字型, 字寬, 字距, 左緣 x, 基線 y, 不透明度, 顏色} 和整組的垂直中心。"""
    from PIL import ImageFont
    st = TITLE_STYLES[t.get("style", "line")]
    main, sub, kick = t["text"], t.get("sub"), t.get("kicker")
    texts = {"chapter": [kick, main, sub], "reels_italic": [kick, main]}.get(t.get("style"), [main, sub])
    rows = []
    for (size, track, font, alpha), s, col in zip(st["lines"], texts, st.get("colors", [(255, 255, 255)] * 3)):
        if not s:
            continue
        path = find_font(t.get("font") or font)
        s = map_text_for_font(path, s)
        check_glyphs(path, s)
        px, limit = size * w, w * 0.86
        width = lambda p: sum(ImageFont.truetype(path, int(p)).getlength(ch) for ch in s) + p * track * (len(s) - 1)
        if t.get("style") != "vertical_spine" and width(px) > limit:
            px *= limit / width(px)
        f = ImageFont.truetype(path, int(px))
        rows.append({"s": s, "f": f, "adv": [f.getlength(ch) for ch in s], "sp": px * track, "px": px, "alpha": alpha, "col": col})
    gap = st["gap"] * w
    cy = t.get("y", st["y"]) * h
    y = cy - (sum(r["px"] for r in rows) + gap * (len(rows) - 1)) / 2
    for r in rows:
        r["w"] = sum(r["adv"]) + r["sp"] * (len(r["s"]) - 1)
        r["cx"] = st["x"] * w + r["w"] / 2 if "x" in st else w / 2
        r["y"] = y + r["px"] * 0.88  # 中文字身約在基線上 0.88、下 0.12，用基線排才不會上下兩行貼在一起
        y += r["px"] + gap
    return rows, cy


def _draw_row(img, mask, r, k=1.0, dy=0.0, spread=1.0):
    from PIL import ImageDraw
    if k <= 0.004:
        return
    sp = r["sp"] * spread
    x = r["cx"] - (sum(r["adv"]) + sp * (len(r["s"]) - 1)) / 2
    d, m = ImageDraw.Draw(img), ImageDraw.Draw(mask)
    for ch, a in zip(r["s"], r["adv"]):
        d.text((x, r["y"] + dy), ch, font=r["f"], fill=(*r["col"], int(r["alpha"] * k)), anchor="ls")
        m.text((x, r["y"] + dy), ch, font=r["f"], fill=int(255 * k), anchor="ls")
        x += a + sp


def _with_shadow(img, mask, style, w):
    """只在字邊留一層薄陰影，不墊暗帶、不做大片黑影（使用者 2026-12-25 指定）。"""
    from PIL import Image, ImageChops, ImageFilter
    if style == "reels_italic":
        a = mask.filter(ImageFilter.GaussianBlur(max(3, int(w * 0.005)))).point(lambda v: int(v * 0.5))
    else:
        tight = mask.filter(ImageFilter.GaussianBlur(w * 0.0028)).point(lambda v: int(v * 0.42))
        soft = mask.filter(ImageFilter.GaussianBlur(w * 0.013)).point(lambda v: int(v * 0.22))
        a = ImageChops.lighter(tight, soft)
    shadow = Image.new("RGBA", img.size, (10, 14, 20, 0))
    shadow.putalpha(a)
    return Image.alpha_composite(shadow, img)


def _spine(img, mask, t, w, h, k):
    """直排片名：靠右，一個字一個字落下，下面一條細線和橫排小字。k(延遲, 秒數) 回傳進場進度 0–1。"""
    from PIL import ImageDraw
    rows, _ = _rows(t, w, h)
    main, x = rows[0], w * 0.872
    step = min(main["px"] * 1.18, h * 0.5 / len(main["s"]))
    top = h * 0.27
    for i, ch in enumerate(main["s"]):
        p = k(i * 0.12, 0.85)
        _draw_row(img, mask, {**main, "s": ch, "adv": [main["adv"][i]], "cx": x, "y": top + main["px"] * 0.88 + i * step}, p, -10 * (1 - p))
    end, p = top + len(main["s"]) * step, k(0.48, 0.55)
    ImageDraw.Draw(img).rectangle([x - 1, end + 20, x + 1, end + 20 + 60 * p], fill=(255, 255, 255, int(170 * p)))
    if len(rows) > 1:
        r, p = rows[1], k(0.72, 0.8)
        cx = min(x, w * 0.95 - r["w"] / 2)  # 小字太長時往左移，不超出畫面
        _draw_row(img, mask, {**r, "cx": cx, "y": end + 110 + r["px"]}, p, -6 * (1 - p))


def make_animated_title(t, w, h, fps, out_mov):
    """RGBA 微動態字卡：和靜態字卡同一套字型與排版，一行一行往上浮現，結尾淡出。"""
    from PIL import Image
    style = t.get("style", "line")
    dur = max(0.5, t["end"] - t["start"])
    rows, cy = _rows(t, w, h)
    shear = t.get("shear", TITLE_STYLES[style].get("shear", 0))
    fade = min(0.75, dur * 0.25)
    proc = subprocess.Popen(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
         "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-",
         "-c:v", "qtrle", "-pix_fmt", "argb", str(out_mov)],
        stdin=subprocess.PIPE,
    )
    for i in range(max(1, round(dur * fps))):
        sec = i / fps
        out_k = _ease_in_out_sine((dur - sec) / fade)
        img, mask = Image.new("RGBA", (w, h), (255, 255, 255, 0)), Image.new("L", (w, h), 0)
        if style == "vertical_spine":
            _spine(img, mask, t, w, h, lambda delay, d: _ease_out_cubic((sec - delay) / d))
        else:
            for n, r in enumerate(rows):
                p = _ease_out_cubic((sec - n * 0.14) / (0.3 if style == "reels_italic" else 1.0))
                _draw_row(img, mask, r, p, 12 * (1 - p), 0.8 + 0.2 * p)
        if shear:
            img, mask = _shear_rgba(img, shear, cy), _shear_rgba(mask, shear, cy)
        frame = _with_shadow(img, mask, style, w)
        if out_k < 1:
            frame.putalpha(frame.getchannel("A").point(lambda v: int(v * out_k)))
        proc.stdin.write(frame.tobytes())
    proc.stdin.close()
    proc.wait()
    assert proc.returncode == 0, f"微動態字卡編碼失敗：{out_mov}"


def make_title(t, w, h, out):
    """靜態字卡，存成透明 PNG。t = {"style", "text", "sub"?, "kicker"?, "font"?, "y"?}。"""
    from PIL import Image
    style = t.get("style", "line")
    img, mask = Image.new("RGBA", (w, h), (255, 255, 255, 0)), Image.new("L", (w, h), 0)
    if style == "vertical_spine":
        _spine(img, mask, t, w, h, lambda delay, d: 1.0)
    else:
        rows, cy = _rows(t, w, h)
        for r in rows:
            _draw_row(img, mask, r)
        shear = t.get("shear", TITLE_STYLES[style].get("shear", 0))
        if shear:
            img, mask = _shear_rgba(img, shear, cy), _shear_rgba(mask, shear, cy)
    _with_shadow(img, mask, style, w).save(out)


def _thickest_stroke_center_radius(img):
    from PIL import ImageFilter
    import numpy as np
    cur, r = img.point(lambda v: 255 * (v > 127)), 0
    while (nxt := cur.filter(ImageFilter.MinFilter(3))).getbbox():
        cur, r = nxt, r + 1
    ys, xs = np.nonzero(np.asarray(cur))
    i = ((xs - img.width / 2) ** 2 + (ys - img.height / 2) ** 2).argmin()
    return float(xs[i]) + 0.5, float(ys[i]) + 0.5, max(r, 1)


HOLLOW_HOLD = 0.45
HOLLOW_ZOOM = 0.16


def make_hollow_title(o, w, h, fps, out_mov):
    from PIL import Image, ImageDraw, ImageFont
    import numpy as np
    text, dur = o["props"]["text"], o["end"] - o["start"]
    path = find_font(o["props"].get("font") or "NotoSansTC-VF.ttf")
    text = map_text_for_font(path, text)
    check_glyphs(path, text)
    K, n = 4, len(text)
    size = min(w * 0.8 / (n + 0.12 * (n - 1)), h * 0.26)
    font = ImageFont.truetype(path, int(size * K))
    if not o["props"].get("font"):
        font.set_variation_by_axes([800])
    big = Image.new("L", (int((n * size * 1.12 + 80) * K), int(size * 1.5 * K)))
    for i, ch in enumerate(text):
        x = big.width / 2 + (i - (n - 1) / 2) * size * 1.12 * K
        ImageDraw.Draw(big).text((x, big.height / 2), ch, font=font, fill=255, anchor="mm")
    half, small = big.reduce(2), big.reduce(K)
    px, py, r = _thickest_stroke_center_radius(small)
    x0, y0 = w / 2 + px - small.width / 2, h * 0.46 + py - small.height / 2
    full = math.hypot(w / 2, h / 2) / r * 1.12
    hold_end, pass_end = dur * HOLLOW_HOLD, dur * 0.85

    def mask(t):
        u = max(0.0, min(1.0, (t - hold_end) / (pass_end - hold_end)))
        if u >= 1:
            return np.full((h, w), 255.0)
        push = 1 + 0.05 * min(t, hold_end) / hold_end
        s = push * (full / push) ** min(1.0, u ** 2.1 * (1 - 0.35 * u) / 0.65)
        k = 1 - (1 - min(u * 1.25, 1)) ** 2
        sx, sy = x0 + (w / 2 - x0) * k, y0 + (h / 2 - y0) * k
        src, m = (half, K / 2) if s < 2 else (big, K)
        return np.asarray(src.transform(
            (w, h), Image.Transform.AFFINE, (m / s, 0, (px - sx / s) * m, 0, m / s, (py - sy / s) * m),
            resample=Image.Resampling.BILINEAR), float)

    proc = subprocess.Popen(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba",
         "-s", f"{w}x{h}", "-r", str(fps), "-i", "-", "-c:v", "qtrle", "-pix_fmt", "argb", str(out_mov)],
        stdin=subprocess.PIPE,
    )
    frame = np.zeros((h, w, 4), np.uint8)
    for i in range(math.ceil(pass_end * fps)):
        t = i / fps
        blur = [t + j / 16 / fps for j in range(8)] if t >= hold_end else [t]
        p = min(t / 0.7, 1)
        frame[..., 3] = 255.5 - sum(map(mask, blur)) / len(blur) * p * p * (3 - 2 * p)
        proc.stdin.write(frame.tobytes())
    proc.stdin.close()
    proc.wait()
    assert proc.returncode == 0, f"鏤空字編碼失敗：{out_mov}"


def hollow_settle(o):
    s, d = o["start"], o["end"] - o["start"]
    m = f"(0.5-0.5/(1+{HOLLOW_ZOOM}*pow(1-clip((in/30-{s + d * HOLLOW_HOLD:.3f})/{d * (1 - HOLLOW_HOLD):.3f},0,1),3)))"
    l, r, t, b = f"W*{m}", f"W*(1-{m})", f"H*{m}", f"H*(1-{m})"
    return (f"perspective=x0='{l}':y0='{t}':x1='{r}':y1='{t}':x2='{l}':y2='{b}':x3='{r}':y3='{b}'"
            f":interpolation=cubic:eval=frame:enable='between(t,{s},{o['end']})'")


def remotion_render(o, kind, cache):
    """Remotion 畫透明 ProRes 4444；同樣的元件和參數只畫一次。"""
    props = {**o["props"], "type": kind, "duration": round(o["end"] - o["start"], 3)}
    key = hashlib.sha1(json.dumps([o["comp"], props], sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:10]
    out = cache / f"{o['comp']}_{key}.mov"
    if not out.exists():
        cache.mkdir(exist_ok=True)
        pf = cache / f"{key}.json"
        pf.write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")
        run([
            shutil.which("npx"), "remotion", "render", "src/index.ts", o["comp"], out, f"--props={pf}",
            "--codec=prores", "--prores-profile=4444", "--pixel-format=yuva444p10le", "--image-format=png",
            f"--public-dir={ROOT / 'library' / 'fonts'}", "--log=error",
        ], cwd=REMOTION)
        pf.unlink()
    return out
