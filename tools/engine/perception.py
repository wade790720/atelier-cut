"""Generic Shot Card perception engine for Atelier Cut.

Scans any project's raw/ folder and produces structured, cached Shot Cards:
  - work/perception/shots.json       (structured metadata, signals, highlights, optional VLM semantics)
  - work/perception/shots.md         (human- and AI-readable overview table)
  - work/perception/embeddings.npz   (optional local CLIP embeddings for visual echo / match-cut search)

Design principles:
  1. Project-agnostic: zero hardcoded project names or one-off labels.
  2. Incremental cache: keyed by (relative_path, size, mtime_ns); adding new footage only analyzes new files.
  3. Graceful degradation: Layer A (signal/motion/audio/color) runs 100% locally with no GPU/LLM required.
     Layer B (--vision via local Ollama VLM, --clip via local CLIP ONNX) enriches cards when requested.
"""
import base64
import hashlib
import io
import json
import subprocess
import sys
import urllib.request
from collections import Counter
from pathlib import Path

import av
import numpy as np
from PIL import Image, ImageDraw, ImageOps

_TOOLS = str(Path(__file__).resolve().parents[1])
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from atelier.audio import mean_volume
from atelier.common import IMAGE, MEDIA, ROOT, _media_info, probe

VIDEO_EXTS = MEDIA - {".mp3", ".wav", ".m4a"}
SCENES = (
    "travel", "street", "city", "nature", "sky", "indoor", "food",
    "people", "portrait", "pet", "sport", "live_event", "workspace",
    "screen", "document", "product", "other",
)
GAZES = ("camera", "away", "none")
TONES = ("calm", "warm", "energetic", "melancholic", "dramatic", "playful", "neutral")
ROLES = ("opener", "establishing", "action", "reaction", "detail", "climax", "closer", "skip")


def _write_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def _read_json(path: Path, default=None):
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _auto_scene_grade(luma: float, rgb: list[int]) -> str:
    r, g, b = rgb
    if luma < 72:
        return "night_neon"
    if b > r + 14 and luma > 105:
        return "sky_ocean"
    if r > b + 16:
        return "indoor_warm"
    return "daylight_travel"


def _orientation(w: int, h: int) -> str:
    if h > w * 1.05:
        return "portrait"
    if w > h * 1.05:
        return "landscape"
    return "square"


def _detect_highlight(samples: list[list], duration: float) -> dict:
    """Find peak visual motion moment using smoothed frame-to-frame luma delta."""
    if not samples or duration <= 0:
        return {"peak_s": 0.0, "window": [0.0, round(min(duration, 3.0), 2)], "motion_avg": 0.0, "motion_peak": 0.0}
    ts = np.array([s[0] for s in samples], dtype=float)
    deltas = np.array([s[3] for s in samples], dtype=float)
    if len(deltas) >= 3:
        kernel = np.array([0.25, 0.5, 0.25])
        smooth = np.convolve(deltas, kernel, mode="same")
    else:
        smooth = deltas
    # Avoid very first sample (delta=0) and tiny edge artifacts when possible
    if len(smooth) > 2:
        smooth[0] = 0.0
    idx = int(np.argmax(smooth))
    peak_s = float(ts[idx])
    win_start = max(0.0, peak_s - 1.5)
    win_end = min(duration, max(win_start + 2.5, peak_s + 1.5))
    if win_end - win_start < 2.0 and duration >= 2.0:
        win_start = max(0.0, win_end - 2.5)
    return {
        "peak_s": round(peak_s, 2),
        "window": [round(win_start, 2), round(win_end, 2)],
        "motion_avg": round(float(deltas[1:].mean()) if len(deltas) > 1 else 0.0, 2),
        "motion_peak": round(float(smooth[idx]), 2),
    }


def analyze_signal(path: Path, rel_key: str) -> dict:
    """Layer A: Pure local technical, color, motion, and audio analysis (no LLM required)."""
    stat = path.stat()
    ext = path.suffix.lower()
    base = {
        "file": rel_key,
        "name": path.name,
        "kind": "image" if ext in IMAGE else "video",
        "bytes": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }

    if ext in IMAGE:
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            w, h = im.size
            arr = np.asarray(im.resize((48, 48)), dtype=float)
            y = arr @ np.array([0.2126, 0.7152, 0.0722])
            rgb = arr.mean((0, 1)).round().astype(int).tolist()
            luma = round(float(y.mean()), 1)
            contrast = round(float(y.std()), 1)
        return {
            **base,
            "width": w,
            "height": h,
            "orientation": _orientation(w, h),
            "duration_s": 0.0,
            "fps": 0.0,
            "hdr": False,
            "has_audio": False,
            "audio_db": None,
            "audio_type": "none",
            "luma": luma,
            "contrast": contrast,
            "rgb": rgb,
            "suggested_grade": _auto_scene_grade(luma, rgb),
            "highlight": {"peak_s": 0.0, "window": [0.0, 2.5], "motion_avg": 0.0, "motion_peak": 0.0},
        }

    # Video analysis via PyAV + ffprobe
    mi = _media_info(path)
    pinfo = probe(path)
    has_audio = any(s.get("codec_type") == "audio" for s in pinfo.get("streams", []))
    dur = float(pinfo.get("format", {}).get("duration") or 0.0)

    samples = []
    with av.open(str(path)) as media:
        v = media.streams.video[0]
        v.thread_count = 2
        if dur <= 0:
            dur = float(v.duration * v.time_base if v.duration else (media.duration or 0) / 1e6)
        step = 0.25 if dur <= 20 else max(0.35, dur / 60.0)
        if dur > 45:
            v.codec_context.skip_frame = "NONKEY"
        prev = None
        last = -1.0
        for f in media.decode(v):
            t = float(f.time or 0.0)
            if t - last < step:
                continue
            last = t
            arr = f.to_ndarray(format="rgb24", width=48, height=48).astype(float)
            y = arr @ np.array([0.2126, 0.7152, 0.0722])
            delta = 0.0 if prev is None else float(np.abs(y - prev).mean())
            samples.append([
                round(t, 2),
                round(float(y.mean()), 1),
                round(float(y.std()), 1),
                round(delta, 2),
                *arr.mean((0, 1)).round().astype(int).tolist(),
            ])
            prev = y

    if samples:
        luma = round(float(np.median([s[1] for s in samples])), 1)
        contrast = round(float(np.median([s[2] for s in samples])), 1)
        rgb = [int(round(float(np.median([s[i] for s in samples])))) for i in (4, 5, 6)]
    else:
        luma, contrast, rgb = 120.0, 30.0, [120, 120, 120]

    audio_db = None
    audio_type = "none"
    if has_audio and dur > 0.2:
        sample_len = min(dur, 10.0)
        audio_db = round(mean_volume(path, 0.0, sample_len), 1)
        if audio_db <= -55:
            audio_type = "silent"
        elif audio_db <= -26:
            audio_type = "ambient"
        else:
            audio_type = "active"

    return {
        **base,
        "width": mi["w"],
        "height": mi["h"],
        "orientation": _orientation(mi["w"], mi["h"]),
        "duration_s": round(dur, 2),
        "fps": round(mi["fps"], 2),
        "hdr": bool(mi["hdr"]),
        "has_audio": has_audio,
        "audio_db": audio_db,
        "audio_type": audio_type,
        "luma": luma,
        "contrast": contrast,
        "rgb": rgb,
        "suggested_grade": _auto_scene_grade(luma, rgb),
        "highlight": _detect_highlight(samples, dur),
    }


def extract_key_frames(path: Path, card: dict) -> list[Image.Image]:
    """Extract 1 frame for images or 3 representative frames (early, highlight/mid, late) for videos."""
    if card["kind"] == "image":
        with Image.open(path) as im:
            im.draft("RGB", (360, 360))
            return [ImageOps.exif_transpose(im).convert("RGB")]
    dur = max(0.2, card.get("duration_s", 1.0))
    peak = card.get("highlight", {}).get("peak_s", dur * 0.5)
    times = sorted({
        round(max(0.0, min(dur - 0.05, dur * 0.18)), 2),
        round(max(0.0, min(dur - 0.05, peak if 0.1 * dur < peak < 0.9 * dur else dur * 0.5)), 2),
        round(max(0.0, min(dur - 0.05, dur * 0.82)), 2),
    })
    out = []
    for t in times:
        r = subprocess.run(
            ["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(path),
             "-frames:v", "1", "-vf", "scale=-2:220", "-f", "image2pipe", "-vcodec", "png", "-"],
            capture_output=True,
        )
        if r.stdout:
            out.append(Image.open(io.BytesIO(r.stdout)).convert("RGB"))
    return out


def _build_vision_strip(raw_dir: Path, cards: list[dict]) -> bytes:
    img = Image.new("RGB", (680, 180 * len(cards)), "#181818")
    draw = ImageDraw.Draw(img)
    for i, c in enumerate(cards):
        fs = extract_key_frames(raw_dir / c["file"], c)
        if not fs:
            continue
        slot_w = 610 // len(fs)
        for j, f in enumerate(fs):
            f.thumbnail((slot_w, 172))
            img.paste(f, (50 + j * slot_w, 4 + 180 * i))
        draw.text((8, 72 + 180 * i), str(i + 1), fill="white")
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return buf.getvalue()


def _ask_ollama(jpeg_bytes: bytes, count: int, model: str, endpoint: str) -> list[dict]:
    prompt = (
        f"Exactly {count} horizontal numbered rows. Each row is ONE media file shown by 1 or 3 frames. "
        f"Analyze each row top to bottom and return JSON with a `rows` array of exactly {count} objects. "
        f"Fields per object: "
        f"id (1..{count}), "
        f"scene (one of {' '.join(SCENES)}), "
        f"subject (concise visible subject & action in Traditional Chinese, max 15 chars, no guessing names or cities), "
        f"gaze (one of {' '.join(GAZES)}: camera if person looks at lens, away if candid/not looking, none if no people), "
        f"emotion_tone (one of {' '.join(TONES)}), "
        f"shot_role (one of {' '.join(ROLES)}; use skip for blurry/accidental/screenshots/receipts), "
        f"best_frame (integer 1..3 for clearest frame; 1 for single-frame photo), "
        f"privacy_risk (boolean, true ONLY for readable personal data, receipts, chat screenshots, IDs)."
    )
    fields = {
        "id": {"type": "integer"},
        "scene": {"type": "string", "enum": list(SCENES)},
        "subject": {"type": "string"},
        "gaze": {"type": "string", "enum": list(GAZES)},
        "emotion_tone": {"type": "string", "enum": list(TONES)},
        "shot_role": {"type": "string", "enum": list(ROLES)},
        "best_frame": {"type": "integer"},
        "privacy_risk": {"type": "boolean"},
    }
    payload = {
        "model": model,
        "prompt": prompt,
        "images": [base64.b64encode(jpeg_bytes).decode()],
        "think": False,
        "stream": False,
        "format": {
            "type": "object",
            "properties": {
                "rows": {
                    "type": "array",
                    "minItems": count,
                    "maxItems": count,
                    "items": {"type": "object", "properties": fields, "required": list(fields)},
                }
            },
            "required": ["rows"],
        },
        "options": {"num_ctx": 4096, "num_predict": 1200, "temperature": 0},
    }
    req = urllib.request.Request(
        endpoint,
        json.dumps(payload).encode("utf-8"),
        {"Content-Type": "application/json"},
    )
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=360) as resp:
        return json.loads(json.load(resp)["response"])["rows"]


def enrich_with_vision(raw_dir: Path, cards: list[dict], model: str = "qwen3.5:9b", batch_size: int = 6):
    """Layer B1: Enrich Shot Cards with local Ollama VLM semantics."""
    endpoint = "http://127.0.0.1:11434/api/generate"
    pending = [c for c in cards if not c.get("vision") or c["vision"].get("model") != model]
    if not pending:
        return

    def _run_batch(group: list[dict]):
        data = _build_vision_strip(raw_dir, group)
        try:
            rows = _ask_ollama(data, len(group), model, endpoint)
            assert len(rows) == len(group)
            for idx, (c, r) in enumerate(zip(group, rows), 1):
                assert int(r["id"]) == idx
                c["vision"] = {
                    "model": model,
                    "scene": r["scene"],
                    "subject": r["subject"].strip(),
                    "gaze": r["gaze"],
                    "emotion_tone": r["emotion_tone"],
                    "shot_role": r["shot_role"],
                    "best_frame": max(1, min(3, int(r["best_frame"]))),
                    "privacy_risk": bool(r["privacy_risk"]),
                }
        except urllib.error.URLError as exc:
            raise ConnectionError(f"無法連線到本機 Ollama（{endpoint}）：{exc.reason}") from exc
        except (AssertionError, KeyError, ValueError, TypeError):
            if len(group) == 1:
                raise
            mid = len(group) // 2
            _run_batch(group[:mid])
            _run_batch(group[mid:])

    for i in range(0, len(pending), batch_size):
        group = pending[i:i + batch_size]
        _run_batch(group)
        print(f"vision：{min(i + batch_size, len(pending))}/{len(pending)}", file=sys.stderr, flush=True)


def enrich_with_clip(raw_dir: Path, cards: list[dict], out_npz: Path):
    """Layer B2: Compute local CLIP image embeddings for visual echo / match-cut search."""
    model_dir = ROOT / "tools" / "models" / "clip"
    vision_onnx = model_dir / "vision_model_quantized.onnx"
    if not vision_onnx.is_file():
        print(f"略過 CLIP：找不到 {vision_onnx}", file=sys.stderr)
        return
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    sess = ort.InferenceSession(str(vision_onnx), opts, providers=["CPUExecutionProvider"])

    def _norm(x):
        return x / np.maximum(1e-9, np.linalg.norm(x, axis=-1, keepdims=True))

    def _encode(im):
        a = np.asarray(ImageOps.fit(im.convert("RGB"), (224, 224), method=Image.Resampling.BICUBIC)) / 255.0
        return ((a - [0.48145466, 0.4578275, 0.40821073]) / [0.26862954, 0.26130258, 0.27577711]).transpose(2, 0, 1).astype("float32")

    existing = {}
    if out_npz.is_file():
        z = np.load(out_npz, allow_pickle=False)
        for name, vec in zip(z["names"].tolist(), z["vectors"]):
            existing[name] = vec

    names, vecs = [], []
    for idx, c in enumerate(cards, 1):
        key = c["file"]
        if key in existing:
            names.append(key)
            vecs.append(existing[key])
            continue
        fs = extract_key_frames(raw_dir / key, c)
        if not fs:
            continue
        x = _norm(sess.run(None, {"pixel_values": np.stack([_encode(f) for f in fs])})[0])
        v = _norm(x.mean(0))
        names.append(key)
        vecs.append(v)
        if idx % 10 == 0:
            print(f"clip：{idx}/{len(cards)}", file=sys.stderr, flush=True)

    out_npz.parent.mkdir(parents=True, exist_ok=True)
    np.savez(out_npz, names=np.array(names), vectors=np.array(vecs, dtype=np.float32))
    print(f"CLIP embeddings 已更新：{out_npz}（{len(names)} 筆）", file=sys.stderr)


def render_markdown_summary(project_name: str, cards: list[dict]) -> str:
    n_vid = sum(1 for c in cards if c["kind"] == "video")
    n_img = sum(1 for c in cards if c["kind"] == "image")
    n_hdr = sum(1 for c in cards if c.get("hdr"))
    n_risk = sum(1 for c in cards if c.get("vision", {}).get("privacy_risk"))
    grades = Counter(c.get("suggested_grade", "unknown") for c in cards)
    scenes = Counter(c["vision"]["scene"] for c in cards if c.get("vision"))

    lines = [
        f"# 素材理解總覽（Shot Cards）：{project_name}",
        "",
        f"- 素材總數：**{len(cards)}**（影片 {n_vid}、照片 {n_img}）",
        f"- HDR 素材：**{n_hdr}** 支（剪輯前建議執行 `studio.py ingest` 轉 BT.709 SDR）",
        f"- 調色場景分布：" + "、".join(f"`{k}` {v}" for k, v in grades.most_common()),
    ]
    if scenes:
        lines.append(f"- 語意場景分布：" + "、".join(f"`{k}` {v}" for k, v in scenes.most_common()))
        lines.append(f"- 疑似個資/截圖風險：**{n_risk}** 件")

    lines += [
        "",
        "| 檔名 | 類型 | 方向 | 時長 | 音訊 | 建議高光區間 | 調色 | 語意摘要（Vision） | 角色 / 視線 / 風險 |",
        "| --- | --- | --- | ---: | --- | --- | --- | --- | --- |",
    ]
    for c in cards:
        hl = c.get("highlight", {})
        win = f"{hl['window'][0]:.1f}–{hl['window'][1]:.1f}s" if c["kind"] == "video" else "photo"
        aud = c.get("audio_type", "none")
        if c.get("audio_db") is not None:
            aud = f"{aud} ({c['audio_db']}dB)"
        hdr_tag = " **HDR**" if c.get("hdr") else ""
        v = c.get("vision")
        if v:
            desc = f"`{v['scene']}` {v['subject']}（{v['emotion_tone']}）"
            meta = f"{v['shot_role']} / {v['gaze']}" + (" / **⚠風險**" if v.get("privacy_risk") else "")
        else:
            desc = "—"
            meta = "—"
        lines.append(
            f"| `{c['file']}` | {c['kind']}{hdr_tag} | {c['orientation']} | {c['duration_s']:.1f}s | {aud} | {win} | `{c['suggested_grade']}` | {desc} | {meta} |"
        )
    lines.append("")
    return "\n".join(lines)


def understand_project(
    target: Path,
    *,
    vision: bool = False,
    vision_model: str = "qwen3.5:9b",
    clip: bool = False,
    limit: int | None = None,
    force: bool = False,
) -> dict:
    """Analyze all raw media in a project directory (or direct folder) and write Shot Cards."""
    target = Path(target).resolve()
    if (target / "raw").is_dir():
        project_dir = target
        raw_dir = target / "raw"
        out_dir = target / "work" / "perception"
    else:
        project_dir = target
        raw_dir = target
        out_dir = target / "_perception"

    shots_path = out_dir / "shots.json"
    prev_data = {} if force else (_read_json(shots_path, {}) or {})
    prev_map = {c["file"]: c for c in prev_data.get("shots", [])}

    media_files = [
        p for p in sorted(raw_dir.rglob("*"))
        if p.is_file()
        and "_原檔備份_HEVC" not in p.parts
        and "_perception" not in p.parts
        and p.suffix.lower() in (VIDEO_EXTS | IMAGE)
    ]
    if limit is not None:
        media_files = media_files[:limit]

    cards = []
    reused = 0
    for idx, p in enumerate(media_files, 1):
        rel = p.relative_to(raw_dir).as_posix()
        st = p.stat()
        old = prev_map.get(rel)
        if old and old.get("bytes") == st.st_size and old.get("mtime_ns") == st.st_mtime_ns:
            cards.append(old)
            reused += 1
        else:
            cards.append(analyze_signal(p, rel))
            if idx % 10 == 0 or idx == len(media_files):
                print(f"signal：{idx}/{len(media_files)}（快取命中 {reused}）", file=sys.stderr, flush=True)

    if vision:
        try:
            enrich_with_vision(raw_dir, cards, model=vision_model)
        except ConnectionError as exc:
            print(f"⚠ {exc}；已保留 Layer A 訊號分析結果。", file=sys.stderr)

    if clip:
        enrich_with_clip(raw_dir, cards, out_dir / "embeddings.npz")

    result = {
        "schema_version": 1,
        "project": project_dir.name,
        "raw_dir": raw_dir.as_posix(),
        "count": len(cards),
        "shots": cards,
    }
    _write_json(shots_path, result)
    md_path = out_dir / "shots.md"
    md_path.write_text(render_markdown_summary(project_dir.name, cards), encoding="utf-8")
    print(f"Shot Cards 完成：{shots_path}（{len(cards)} 件素材，快取命中 {reused}）")
    print(f"總覽表：{md_path}")
    return result
