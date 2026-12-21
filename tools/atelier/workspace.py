"""Workspace management commands: new, ingest, grab, learn, analyze, and catalog."""
import datetime
import json
import re
import shutil
import subprocess
from pathlib import Path

from .audio import loudness
from .common import BT709_SCALE, BT709_SETPARAMS, ENC, FONT_EXTS, LUT_EXTS, MEDIA, ROOT, TEMPLATE, duration, probe, run, workdir


def cmd_new(a):
    base = ROOT / "projects"
    day = datetime.date.today().strftime("%y%m%d")
    n = 1 + sum(1 for p in base.glob(f"{day}-{a.type}*") if p.is_dir())
    dest = base / f"{day}-{a.type}{n:02d}-{a.topic}"
    shutil.copytree(TEMPLATE, dest)
    for f in ("brief.md", "work/edit.json"):
        p = dest / f
        p.write_text(
            p.read_text(encoding="utf-8").replace("{TYPE}", a.type).replace("{TOPIC}", a.topic),
            encoding="utf-8",
        )
    print(dest)


def cmd_grab(a):
    dest = ROOT / "references" / a.category
    dest.mkdir(parents=True, exist_ok=True)
    run([
        "yt-dlp", "-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b",
        "--merge-output-format", "mp4", "--write-info-json", "--no-playlist",
        "-o", str(dest / "%(title).80s.%(ext)s"), a.url,
    ])


def cmd_analyze(a):
    src = Path(a.input)
    log = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(src), "-vf",
         f"scale=320:-2,select='gt(scene,{a.threshold})',showinfo", "-an", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    ).stderr
    cuts = [float(x) for x in re.findall(r"pts_time:([\d.]+)", log)]
    total = duration(src)
    edges = [0.0, *cuts, total]
    shots = [b - a_ for a_, b in zip(edges, edges[1:])]
    per_min = [sum(1 for c in cuts if m * 60 <= c < (m + 1) * 60) for m in range(int(total // 60) + 1)]
    result = {
        "file": src.name, "duration_s": round(total, 1), "cuts": len(cuts),
        "avg_shot_s": round(total / len(shots), 2), "shortest_shot_s": round(min(shots), 2),
        "longest_shot_s": round(max(shots), 2), "cuts_per_minute": per_min,
        "cut_times": [round(c, 2) for c in cuts],
    }
    base_dir = workdir(src)
    if (ROOT / "references") in src.resolve().parents:
        base_dir = base_dir / "_meta"
        base_dir.mkdir(exist_ok=True)
    out = base_dir / (src.stem + "_analyze.json")
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "cut_times"}, ensure_ascii=False, indent=1))


def cmd_ingest(a):
    """毛片自動攝入：偵測 HEVC / HDR 10-bit 影片轉為標準 BT.709 SDR（原檔備份到 _原檔備份_HEVC/ 絕不刪除），可選依月份歸檔。"""
    src_dir = Path(a.folder).resolve()
    assert src_dir.is_dir(), f"找不到資料夾：{src_dir}"
    backup_dir = src_dir / "_原檔備份_HEVC"
    converted = 0
    for f in sorted(src_dir.rglob("*")):
        if not f.is_file() or "_原檔備份_HEVC" in f.parts or f.suffix.lower() not in (MEDIA - {".mp3", ".wav", ".m4a"}):
            continue
        info = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=codec_name,color_transfer,pix_fmt", "-of", "json", str(f)],
            capture_output=True, text=True,
        ).stdout
        streams = json.loads(info).get("streams") or []
        if not streams:
            continue
        st = streams[0]
        is_hdr = st.get("color_transfer") in ("arib-std-b67", "smpte2084")
        is_hevc = st.get("codec_name") == "hevc"
        if is_hdr or (is_hevc and a.transcode_hevc):
            out_mp4 = f.with_suffix(".mp4")
            if out_mp4 == f:
                out_mp4 = f.with_name(f.stem + "_sdr.mp4")
            vf = (
                "zscale=t=linear:npl=100,format=gbrpf32le,tonemap=hable,"
                "zscale=p=bt709:t=bt709:m=bt709:r=tv,format=yuv420p" if is_hdr
                else f"scale=iw:ih:{BT709_SCALE},format=yuv420p,{BT709_SETPARAMS}"
            )
            print(f"轉檔（{'HDR→SDR' if is_hdr else 'HEVC→H264'}）：{f.name} → {out_mp4.name}")
            run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", f, "-vf", vf, *ENC, out_mp4])
            backup_dir.mkdir(exist_ok=True)
            shutil.move(str(f), str(backup_dir / f.name))
            converted += 1
    if a.by_month:
        for f in sorted(src_dir.iterdir()):
            if not f.is_file() or f.name.startswith("."):
                continue
            ym = datetime.datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m")
            dest = src_dir / ym
            dest.mkdir(exist_ok=True)
            shutil.move(str(f), str(dest / f.name))
    print(f"ingest 完成：轉檔 {converted} 支（原檔保留於 _原檔備份_HEVC/）")


def cmd_learn(a):
    """拆解參考片（小紅書 / YouTube / 本地）：產生 6×4 縮圖總覽、節奏與色彩數據，並寫出同名 .md 拆解筆記模板。"""
    src = Path(a.input).resolve()
    assert src.is_file(), f"找不到參考影片：{src}"
    total = duration(src)
    meta_dir = src.parent / "_meta"
    meta_dir.mkdir(exist_ok=True)
    sheet = meta_dir / (src.stem + "_frames.jpg")
    run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", src,
        "-vf", f"fps=24/{max(total, 1):.2f},scale=270:-2,tile=6x4:padding=4", "-frames:v", "1", sheet,
    ])
    lufs, peak = loudness(src)
    log = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(src), "-vf", "select='gt(scene,0.3)',showinfo", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    ).stderr
    cuts = [float(x) for x in re.findall(r"pts_time:([\d.]+)", log)]
    avg_shot = total / (len(cuts) + 1)
    md = src.with_suffix(".md")
    if not md.exists():
        md.write_text("\n".join([
            f"# 參考片拆解：{src.stem}", "",
            f"- 拆解日期：{datetime.date.today()}",
            f"- 總長：{total:.1f} 秒｜偵測切點：{len(cuts)} 刀｜平均鏡長：{avg_shot:.2f} 秒",
            f"- 音訊響度：{lufs:.1f} LUFS｜Peak：{peak:.1f} dBFS",
            f"- 縮圖總覽：`_meta/{sheet.name}`", "",
            "## 1. 結構與情緒弧線", "", "- 開場鉤子（0–3s）：", "- 中段推進：", "- 收尾方式：", "",
            "## 2. 值得吸收的可複用技巧（克制、不炫技）", "", "- ", "",
            "## 3. 不建議照抄的地方（避免過度炫技）", "", "- ", "",
        ]), encoding="utf-8")
    print(f"參考片拆解完成：{md}（{len(cuts)} 刀，平均鏡長 {avg_shot:.2f}s，縮圖 _meta/{sheet.name}）")


def cmd_catalog(a):
    lib = ROOT / "library"
    media, fonts, luts = [], [], {}
    for f in sorted(lib.rglob("*")):
        if not f.is_file() or f.name in ("catalog.json", ".keep"):
            continue
        rel = f.relative_to(ROOT).as_posix()
        ext = f.suffix.lower()
        if ext in MEDIA:
            info = probe(f)
            v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
            media.append({
                "path": rel, "category": f.parent.relative_to(lib).as_posix(),
                "duration_s": round(float(info["format"].get("duration", 0)), 1),
                **({"size": f"{v['width']}x{v['height']}"} if v and "width" in v else {}),
            })
        elif ext in FONT_EXTS:
            entry = {"path": rel, "name": f.name}
            try:
                from PIL import ImageFont
                fam, sty = ImageFont.truetype(str(f), 32).getname()
                entry["family"] = f"{fam} {sty}".strip()
            except Exception:
                pass
            fonts.append(entry)
        elif ext in LUT_EXTS:
            luts.setdefault(f.parent.relative_to(lib).as_posix(), []).append(f.name)
    out = lib / "catalog.json"
    out.write_text(json.dumps({"media": media, "fonts": fonts, "luts": luts}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{out}：{len(media)} 個影音素材、{len(fonts)} 個字型、{sum(map(len, luts.values()))} 個調色 LUT")


def clean_project(project_dir, dry_run=False):
    """清理專案 work/ 內可重建的中繼檔（保留 raw/、out/、edit*.json、.md、.srt、perception/、contact/）。"""
    proj = Path(project_dir).resolve()
    work = proj / "work"
    if not work.is_dir():
        return [], 0
    targets = []
    for p in sorted(work.iterdir()):
        name = p.name
        is_temp_dir = p.is_dir() and (
            name.startswith("_") or name.endswith(("_titles", "_cache", "_tmp", "_stems")) or name in ("titles", "remotion_cache")
        )
        is_temp_file = p.is_file() and (
            name.startswith(("render", "_tmp", "tmp_")) and p.suffix.lower() in (".mp4", ".mov", ".wav", ".aac", ".png", ".txt")
        )
        if is_temp_dir or is_temp_file:
            sz = sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) if p.is_dir() else p.stat().st_size
            targets.append((p, sz))
    total_bytes = sum(sz for _, sz in targets)
    if not dry_run:
        for p, _ in targets:
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink(missing_ok=True)
    return targets, total_bytes


def cmd_clean(a):
    targets, total_bytes = clean_project(a.project, dry_run=a.dry_run)
    tag = "[DRY-RUN] " if a.dry_run else ""
    for p, sz in targets:
        print(f"{tag}{'刪除目錄' if p.is_dir() else '刪除檔案'}：{p.name}（{sz / 1048576:.1f} MB）")
    print(f"{tag}clean 完成：{len(targets)} 項，共釋放 {total_bytes / 1048576:.1f} MB")


def cmd_understand(a):
    """通用素材理解：掃描專案 raw/，產出結構化 Shot Cards（work/perception/shots.json + shots.md）。"""
    from engine.perception import understand_project
    understand_project(
        Path(a.target),
        vision=a.vision,
        vision_model=a.model,
        clip=a.clip,
        limit=a.limit,
        force=a.force,
    )
