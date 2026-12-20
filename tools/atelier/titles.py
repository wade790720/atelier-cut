"""Static & animated title card rendering (Pillow) and Remotion overlay bridge."""
import hashlib
import json
import math
import shutil
import subprocess

from .common import FONT_DIRS, REMOTION, ROOT, check_glyphs, find_font, run


def _ease_out_cubic(p):
    p = max(0.0, min(1.0, p))
    return 1.0 - (1.0 - p) ** 3


def _ease_in_out_sine(p):
    p = max(0.0, min(1.0, p))
    return 0.5 - 0.5 * math.cos(math.pi * p)


def _draw_tracked(img, mask, text, font, cx, y, track, alpha=250, left_x=None, shadow_a=140):
    from PIL import ImageDraw
    if alpha <= 1:
        return
    adv = [font.getlength(ch) for ch in text]
    sp = font.size * track
    tw = sum(adv) + sp * max(0, len(text) - 1)
    x = left_x if left_x is not None else (cx - tw / 2)
    d_img, d_msk = ImageDraw.Draw(img), ImageDraw.Draw(mask)
    sa = int(shadow_a * (alpha / 255.0))
    for ch, a_ in zip(text, adv):
        d_img.text((x, y), ch, font=font, fill=(255, 255, 255, int(alpha)))
        d_msk.text((x, y), ch, font=font, fill=sa)
        x += a_ + sp


def make_animated_title(t, w, h, fps, out_mov):
    """30fps RGBA 微動態字卡（Cubic Ease-Out 浮現＋細微字距呼吸，支援 hero / vertical_spine / chapter / line）。"""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    dur = max(0.5, t["end"] - t["start"])
    nframes = max(1, round(dur * fps))
    st = t.get("style", "line")

    def _font(names, px):
        for name in names:
            hit = next((d / name for d in FONT_DIRS if (d / name).is_file()), None)
            if hit:
                check_glyphs(str(hit), f"{t.get('kicker', '')}{t.get('text', '')}{t.get('sub', '')}")
                return ImageFont.truetype(str(hit), int(px))
        return ImageFont.truetype(find_font("SourceHanSansTW-Light.otf"), int(px))

    fn_zh_k = _font(["SourceHanSansTW-Light.otf", "msjhl.ttc"], w * 0.029)
    fn_zh_m = _font(["SourceHanSansTW-Light.otf", "msjhl.ttc"], w * 0.068)
    fn_zh_l = _font(["SourceHanSansTW-Light.otf", "msjhl.ttc"], w * 0.046)
    fn_en_l = _font(["SF-Pro-Text-Light.otf", "segoeuil.ttf", "SourceHanSansTW-Light.otf"], w * 0.028)
    fn_hero_n = _font(["LINESeedTW_OTF_Th.otf", "SF-Pro-Text-Light.otf", "segoeuil.ttf"], 78 if st == "vertical_spine" else w * 0.132)
    fn_hero_s = _font(["SF-Pro-Text-Light.otf", "segoeuil.ttf", "SourceHanSansTW-Light.otf"], 20 if st == "vertical_spine" else w * 0.025)

    band_base = None
    if st == "chapter":
        cy = h * 0.455
        b = Image.new("L", (w, h), 0)
        ImageDraw.Draw(b).rectangle([0, int(cy - 145), w, int(cy + 185)], fill=78)
        band_base = b.filter(ImageFilter.GaussianBlur(90))
    elif st == "line":
        cy = h * 0.475
        b = Image.new("L", (w, h), 0)
        ImageDraw.Draw(b).rectangle([0, int(cy - 55), w, int(cy + 90)], fill=42)
        band_base = b.filter(ImageFilter.GaussianBlur(65))

    proc = subprocess.Popen(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
         "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-",
         "-c:v", "qtrle", "-pix_fmt", "argb", str(out_mov)],
        stdin=subprocess.PIPE,
    )
    fade_out_d = min(0.75, dur * 0.25)
    for fi in range(nframes):
        sec, rem = fi / fps, dur - fi / fps
        out_k = _ease_in_out_sine(rem / fade_out_d) if rem < fade_out_d else 1.0
        ov, msk = Image.new("RGBA", (w, h), (0, 0, 0, 0)), Image.new("L", (w, h), 0)
        if st == "vertical_spine":
            vx, vy = w - 138, 360 + 165
            for idx, ch in enumerate(t["text"]):
                dly = idx * 0.12
                p_d = _ease_out_cubic((sec - dly) / 0.85)
                a_d = 250 * _ease_out_cubic((sec - dly) / 0.65) * out_k
                _draw_tracked(ov, msk, ch, fn_hero_n, vx, vy + idx * 96 - 10.0 * (1 - p_d), 0.0, a_d, shadow_a=125)
            p_ln = _ease_out_cubic((sec - 0.48) / 0.55)
            if p_ln > 0.01:
                ImageDraw.Draw(ov).rectangle(
                    [vx - 1, int(vy + 408), vx + 1, int(vy + 408 + 60 * p_ln)],
                    fill=(255, 255, 255, int(170 * p_ln * out_k)),
                )
            if t.get("sub"):
                p_s = _ease_out_cubic((sec - 0.72) / 0.80)
                a_s = 220 * _ease_out_cubic((sec - 0.72) / 0.65) * out_k
                _draw_tracked(ov, msk, t["sub"].upper(), fn_hero_s, vx, vy + 488 - 6.0 * (1 - p_s), 0.22, a_s, shadow_a=115)
        elif st == "hero":
            p1 = _ease_out_cubic(sec / 1.35)
            _draw_tracked(
                ov, msk, t["text"], fn_hero_n, w / 2, h * 0.412 + 14 * (1 - p1), 0.24 + 0.06 * p1,
                255 * _ease_out_cubic(sec / 0.85) * out_k, shadow_a=138,
            )
            if t.get("sub"):
                p2 = _ease_out_cubic((sec - 0.32) / 1.25)
                _draw_tracked(
                    ov, msk, t["sub"].upper(), fn_hero_s, w / 2, h * 0.518 + 10 * (1 - p2), 0.78 + 0.12 * p2,
                    232 * _ease_out_cubic((sec - 0.32) / 0.75) * out_k, shadow_a=115,
                )
        elif st == "chapter":
            cy = h * 0.455
            pk, pm, ps = _ease_out_cubic(sec / 0.75), _ease_out_cubic((sec - 0.10) / 0.95), _ease_out_cubic((sec - 0.22) / 0.95)
            if t.get("kicker"):
                _draw_tracked(ov, msk, t["kicker"], fn_zh_k, w / 2, cy - 94 + 8 * (1 - pk), 0.44 + 0.04 * pk, 235 * pk * out_k)
            _draw_tracked(ov, msk, t["text"], fn_zh_m, w / 2, cy - 20 + 12 * (1 - pm), 0.22 + 0.06 * pm, 255 * pm * out_k)
            if t.get("sub"):
                _draw_tracked(ov, msk, t["sub"], fn_en_l, w / 2, cy + 108 + 8 * (1 - ps), 0.34 + 0.04 * ps, 238 * ps * out_k)
        else:
            cy = h * 0.475
            p = _ease_out_cubic(sec / 1.25)
            _draw_tracked(
                ov, msk, t["text"], fn_zh_l, w / 2, cy + 10 * (1 - p), 0.21 + 0.05 * p,
                255 * _ease_out_cubic(sec / 0.90) * out_k,
            )
        shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        shadow.putalpha(msk.filter(ImageFilter.GaussianBlur(14)))
        frame = Image.alpha_composite(shadow, ov)
        if band_base is not None:
            sk = _ease_out_cubic(sec / 0.65) * out_k
            bs = band_base.point(lambda v, k=sk: int(v * k))
            frame = Image.alpha_composite(Image.merge("RGBA", [bs.point(lambda _: 0)] * 3 + [bs]), frame)
        proc.stdin.write(frame.tobytes())
    proc.stdin.close()
    proc.wait()
    assert proc.returncode == 0, f"微動態字卡編碼失敗：{out_mov}"


# 字卡樣式：每行 (字級比例, 字距比例, 字型, 不透明度)；字級以畫面寬度為單位
TITLE_STYLES = {
    "hero": {
        "y": 0.44,
        "lines": [
            (0.19, 0.12, "SourceHanSerifTW-SemiBold.otf", 255),
            (0.036, 0.45, "SourceHanSerifTW-Medium.otf", 225),
        ],
        "gap": 0.05,
    },
    "chapter": {
        "y": 0.46,
        "lines": [
            (0.032, 0.6, "SourceHanSerifTW-Medium.otf", 200),
            (0.085, 0.25, "SourceHanSerifTW-SemiBold.otf", 255),
            (0.028, 0.5, "SourceHanSerifTW-Medium.otf", 190),
        ],
        "gap": 0.035,
    },
    "line": {
        "y": 0.47,
        "lines": [
            (0.06, 0.22, "SourceHanSerifTW-SemiBold.otf", 250),
            (0.03, 0.45, "SourceHanSerifTW-Medium.otf", 210),
        ],
        "gap": 0.03,
    },
    "stamp": {
        "x": 0.075,
        "y": 0.86,
        "lines": [(0.03, 0.35, "SourceHanSerifTW-Medium.otf", 215)],
        "gap": 0,
    },
}


def make_title(t, w, h, out):
    """字卡畫成透明 PNG：寬字距、柔和陰影。t = {"style", "text", "sub"?, "kicker"?}。"""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    st = TITLE_STYLES[t.get("style", "line")]
    texts = {
        "hero": [t["text"], t.get("sub")],
        "chapter": [t.get("kicker"), t["text"], t.get("sub")],
        "line": [t["text"], t.get("sub")],
        "stamp": [t["text"]],
    }[t.get("style", "line")]
    rows = []
    for (size, track, font, alpha), s in zip(st["lines"], texts):
        if not s:
            continue
        fpath = find_font(font)
        check_glyphs(fpath, s)
        f = ImageFont.truetype(fpath, int(size * w))
        adv = [f.getlength(ch) for ch in s]
        sp = size * w * track
        rows.append((s, f, adv, sp, sum(adv) + sp * (len(s) - 1), int(size * w), alpha))
    total = sum(r[5] for r in rows) + st["gap"] * w * (len(rows) - 1)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    mask = Image.new("L", (w, h), 0)
    y = st["y"] * h - total / 2
    for s, f, adv, sp, width, px, alpha in rows:
        x = st["x"] * w if "x" in st else (w - width) / 2
        for ch, a_ in zip(s, adv):
            ImageDraw.Draw(img).text((x, y), ch, font=f, fill=(255, 255, 255, alpha))
            ImageDraw.Draw(mask).text((x, y), ch, font=f, fill=150)
            x += a_ + sp
        y += px + st["gap"] * w
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    shadow.putalpha(mask.filter(ImageFilter.GaussianBlur(w * 0.012)))
    if t.get("style") in ("chapter", "line"):  # 字後面墊一條柔和的暗帶，畫面再亂也讀得到
        band = Image.new("L", (w, h), 0)
        cy = st["y"] * h
        ImageDraw.Draw(band).rectangle([0, cy - total * 0.9, w, cy + total * 0.9], fill=150)
        shadow = Image.alpha_composite(
            Image.merge("RGBA", [band.point(lambda _: 0)] * 3 + [band.filter(ImageFilter.GaussianBlur(total * 0.5))]),
            shadow,
        )
    Image.alpha_composite(shadow, img).save(out)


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
