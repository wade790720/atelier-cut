"""Shared constants and utility helpers for Atelier Cut."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "templates" / "project"
REMOTION = ROOT / "tools" / "remotion"
SPEC = {"S": (1080, 1920), "L": (1920, 1080)}

BT709_SCALE = "out_color_matrix=bt709:out_range=tv"
BT709_SETPARAMS = "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv"
BT709_FLAGS = ["-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
ENC = [
    "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", *BT709_FLAGS,
    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
]

MEDIA = {".mp4", ".mov", ".mp3", ".wav", ".m4a", ".mkv", ".webm"}
IMAGE = {".jpg", ".jpeg", ".png", ".webp"}
FONT_EXTS = {".ttf", ".otf", ".ttc"}
LUT_EXTS = {".cube", ".3dl"}
SHUTTER = "library/sfx/BRS_Camera_D50_ShutterClick1.wav"

FONT_DIRS = [
    ROOT / "library" / "fonts",
    Path.home() / "AppData/Local/Microsoft/Windows/Fonts",
    Path("C:/Windows/Fonts"),
]

# 場景分級調色預設（全部以純淨 BT.709 通透感為基準，避免 match_color 中位數把藍天拉濁）
SCENE_GRADES = {
    "sky_ocean": (
        "eq=contrast=1.04:saturation=1.05,"
        "colorbalance=rs=-0.008:gs=-0.006:bs=0.018:rm=-0.008:gm=-0.004:bm=0.022:rh=-0.004:gh=0.0:bh=0.010,"
        "unsharp=5:5:0.30:5:5:0.0"
    ),
    "indoor_warm": (
        "eq=contrast=1.05:saturation=1.03:gamma=1.03,"
        "colorbalance=rs=-0.014:gs=-0.008:bs=0.022:rm=-0.018:gm=-0.006:bm=0.026:rh=-0.010:gh=0.0:bh=0.014,"
        "curves=m='0/0 0.06/0.055 0.50/0.515 0.92/0.935 1/1',"
        "unsharp=5:5:0.28:5:5:0.0"
    ),
    "night_neon": (
        "eq=contrast=1.07:saturation=1.06:brightness=-0.005,"
        "colorbalance=rs=-0.012:gs=-0.005:bs=0.024:rm=-0.006:gm=0.0:bm=0.014:rh=0.0:gh=0.0:bh=0.008,"
        "curves=m='0/0 0.08/0.065 0.50/0.50 0.88/0.89 1/0.985',"
        "unsharp=5:5:0.32:5:5:0.0"
    ),
    "daylight_travel": (
        "eq=contrast=1.05:saturation=1.06:gamma=1.02,"
        "colorbalance=rs=-0.010:gs=-0.006:bs=0.020:rm=-0.010:gm=-0.004:bm=0.022:rh=-0.005:gh=0.0:bh=0.012,"
        "curves=m='0/0 0.12/0.125 0.50/0.51 0.90/0.92 1/1',"
        "unsharp=5:5:0.32:5:5:0.0"
    ),
}


def workdir(src):
    """raw/ 裡的檔案（含子資料夾）→ 同專案 work/；其他 → 原資料夾。"""
    src = Path(src).resolve()
    raw = next((p for p in src.parents if p.name == "raw"), None)
    if raw:
        d = raw.parent / "work"
        d.mkdir(exist_ok=True)
        return d
    return src.parent


def resolve(path, project):
    """edit.json 裡的路徑：library/ 開頭從工作室根目錄找，其他從專案資料夾找。"""
    return ROOT / path if path.replace("\\", "/").startswith("library/") else project / path


def run(cmd, **kw):
    print(">", " ".join(map(str, cmd)), file=sys.stderr)
    return subprocess.run(list(map(str, cmd)), check=True, **kw)


def duration(f):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)],
        capture_output=True, text=True, check=True,
    )
    return float(out.stdout.strip())


def probe(f):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "format=duration,bit_rate:stream=codec_type,codec_name,width,height,r_frame_rate,"
         "pix_fmt,color_range,color_space,color_primaries,color_transfer", "-of", "json", str(f)],
        capture_output=True, text=True, encoding="utf-8", check=True,
    )
    return json.loads(out.stdout)


def version_suffix(v):
    """edit.json 的 "version": "v5" → 成片叫 final_S_v5.mp4，每一版各自留著不互相覆蓋。"""
    return f"_{v}" if v else ""


def find_lut(name):
    """LUT 可以給路徑、檔名（重磅電影3）或資料夾名（重磅電影 → 該資料夾第一款）。"""
    p = Path(name)
    if p.is_file():
        return p.resolve()
    luts = ROOT / "library" / "luts" / "video"
    hit = next(luts.rglob(f"{p.stem}.cube"), None)
    if hit:
        return hit
    folder = luts / f"{name}-影片"
    cubes = sorted(folder.glob("*.cube"), key=lambda x: (len(x.name), x.name)) if folder.is_dir() else []
    if not cubes:
        sys.exit(f"找不到 LUT：{name}。可用的資料夾：" + "、".join(d.name.removesuffix("-影片") for d in luts.iterdir()))
    return cubes[0]


def find_font(name):
    """字型檔名：先找 library/fonts，再找使用者與系統字型資料夾。"""
    hit = next((d / name for d in FONT_DIRS if (d / name).is_file()), None)
    if not hit:
        sys.exit(f"找不到字型 {name}，請放到 library/fonts/")
    return str(hit)


_CMAP_CACHE = {}
_OPENCC_T2S = None


def _font_cmap(font_path):
    key = str(Path(font_path).resolve())
    if key not in _CMAP_CACHE:
        try:
            from fontTools.ttLib import TTFont
            _CMAP_CACHE[key] = TTFont(key, fontNumber=0).getBestCmap() or {}
        except Exception:
            _CMAP_CACHE[key] = None
    return _CMAP_CACHE[key]


def map_text_for_font(font_path, text):
    """智慧字元映射：先查字型 cmap，缺字時才用 OpenCC t2s 轉成對應簡體碼（支援簡碼映繁字型如 TTZhiHeiF-W4.ttf）。"""
    if not text:
        return text
    cmap = _font_cmap(font_path)
    if not cmap:
        return text
    if all(ch.isspace() or ord(ch) in cmap for ch in text):
        return text
    global _OPENCC_T2S
    if _OPENCC_T2S is None:
        try:
            import opencc
            _OPENCC_T2S = opencc.OpenCC("t2s")
        except Exception:
            _OPENCC_T2S = False
    if not _OPENCC_T2S:
        return text
    out = []
    for ch in text:
        if ch.isspace() or ord(ch) in cmap:
            out.append(ch)
        else:
            alt = _OPENCC_T2S.convert(ch)
            out.append(alt if len(alt) == 1 and ord(alt) in cmap else ch)
    return "".join(out)


def check_glyphs(font_path, text):
    """檢查字型是否缺字（避免繁中「坂」「・」變成豆腐塊）；缺字時回傳缺失字元清單。"""
    cmap = _font_cmap(font_path)
    if not cmap:
        return []
    missing = [ch for ch in text if not ch.isspace() and ord(ch) not in cmap]
    if missing:
        print(
            f"⚠ 字型 {Path(font_path).name} 缺少字元：{''.join(dict.fromkeys(missing))}（建議改用 SourceHanSansTW-Light.otf）",
            file=sys.stderr,
        )
    return missing


def _media_info(f):
    if f.suffix.lower() in IMAGE:
        from PIL import Image, ImageOps
        w, h = ImageOps.exif_transpose(Image.open(f)).size  # iPhone 照片的方向寫在 EXIF
        return {"w": w, "h": h, "fps": 0, "hdr": False}
    v = next(s for s in probe(f)["streams"] if s["codec_type"] == "video")
    num, den = map(float, v.get("r_frame_rate", "0/1").split("/"))
    return {
        "w": v["width"], "h": v["height"], "fps": num / den if den else 0,
        "hdr": v.get("color_transfer") in ("arib-std-b67", "smpte2084"),
    }
