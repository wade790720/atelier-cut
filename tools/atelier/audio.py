"""Audio processing, loudness normalization, silence cutting, stems, and Whisper transcription."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .common import ENC, ROOT, duration, resolve, run, workdir


def split_lines(segments, max_chars):
    """把 whisper 的字級時間切成字幕行：超過字數、遇到標點、或停頓 >0.6s 就斷行。"""
    lines, cur = [], []
    for seg in segments:
        for w in seg["words"]:
            if cur and (
                w["start"] - cur[-1]["end"] > 0.6
                or len("".join(x["word"] for x in cur).strip()) + len(w["word"].strip()) > max_chars
            ):
                lines.append(cur)
                cur = []
            cur.append(w)
            if re.search(r"[，。！？、,.!?]$", w["word"].strip()):
                lines.append(cur)
                cur = []
    if cur:
        lines.append(cur)
    out = []
    for ln in lines:
        text = re.sub(r"^[，。、,.\s]+|[，。、,.\s]+$", "", "".join(x["word"] for x in ln))
        if text:
            out.append({"start": ln[0]["start"], "end": ln[-1]["end"], "text": text})
    return out


def srt_time(t):
    ms = round(t * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def cmd_transcribe(a):
    try:  # Windows 上 GPU 版需要 pip 裝的 nvidia-cublas-cu12 / nvidia-cudnn-cu12 DLL
        import nvidia.cublas
        import nvidia.cudnn
        for m in (nvidia.cublas, nvidia.cudnn):
            d = os.path.join(list(m.__path__)[0], "bin")
            os.add_dll_directory(d)
            os.environ["PATH"] = d + os.pathsep + os.environ["PATH"]
    except ImportError:
        pass
    from faster_whisper import WhisperModel
    import opencc

    cc = opencc.OpenCC("s2twp")
    src = Path(a.input)
    out_dir = Path(a.out) if a.out else workdir(src)
    out_dir.mkdir(parents=True, exist_ok=True)
    model = WhisperModel(a.model, device="cuda", compute_type="float16")
    segs, _ = model.transcribe(
        str(src), language=a.lang, word_timestamps=True, vad_filter=True,
        initial_prompt="以下是繁體中文的句子，有標點符號。" if a.lang.startswith("zh") else None,
    )
    data = []
    for s in segs:
        words = [
            {"start": w.start, "end": w.end, "word": cc.convert(w.word).replace("﹑", "，").replace("﹐", "，")}
            for w in s.words
        ]
        data.append({
            "start": s.start, "end": s.end,
            "text": cc.convert(s.text.strip()).replace("﹑", "，").replace("﹐", "，"),
            "words": words,
        })
        print(f"[{s.start:7.1f}] {data[-1]['text']}", file=sys.stderr)
    lines = split_lines(data, a.max_chars)
    out = lambda ext: out_dir / (src.stem + ext)  # 不用 with_suffix：檔名含「EP.14」會被截掉
    out(".json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    out(".srt").write_text(
        "\n".join(f"{i}\n{srt_time(l['start'])} --> {srt_time(l['end'])}\n{l['text']}\n" for i, l in enumerate(lines, 1)),
        encoding="utf-8",
    )
    out(".txt").write_text("\n".join(d["text"] for d in data), encoding="utf-8")
    print(out(".srt"))


def keep_segments(silences, total, pad, min_keep=0.15):
    """靜音區間 → 要保留的區間，每段前後留 pad 秒呼吸。"""
    keep, t = [], 0.0
    for s, e in silences:
        if s - t > 0:
            keep.append((max(0, t - pad), min(total, s + pad)))
        t = e
    if total - t > 0:
        keep.append((max(0, t - pad), total))
    merged = []
    for s, e in keep:  # pad 造成重疊時合併
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        elif e - s >= min_keep:
            merged.append((s, e))
    return merged


def cmd_cut(a):
    src = Path(a.input)
    out = Path(a.out) if a.out else workdir(src) / "rough_cut.mp4"
    log = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(src), "-af",
         f"silencedetect=n={a.db}dB:d={a.min_silence}", "-vn", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    ).stderr
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", log)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", log)]
    total = duration(src)
    silences = list(zip(starts, ends + [total] * (len(starts) - len(ends))))
    keep = keep_segments(silences, total, a.pad)
    kept = sum(e - s for s, e in keep)
    print(f"原長 {total:.1f}s → 粗剪 {kept:.1f}s（剪掉 {total - kept:.1f}s，{len(keep)} 段）", file=sys.stderr)
    out.with_name(out.stem + "_cuts.json").write_text(json.dumps(keep, indent=1), encoding="utf-8")
    if a.dry_run:
        return
    sel = "+".join(f"between(t,{s:.3f},{e:.3f})" for s, e in keep)
    script = out.with_name(out.stem + "_filter.txt")
    script.write_text(
        f"[0:v]select='{sel}',setpts=N/FRAME_RATE/TB[v];"
        f"[0:a]aselect='{sel}',asetpts=N/SR/TB[a]",
        encoding="utf-8",
    )
    run(["ffmpeg", "-y", "-hide_banner", "-i", src, "-/filter_complex", script, "-map", "[v]", "-map", "[a]", *ENC, out])
    script.unlink()
    print(out)


def music_chain(db, start, tail, total, src="[1:a]"):
    """配樂濾鏡：音量 → 延後進場（淡入 1 秒）→ 片尾混響＋延遲回聲尾巴。輸出標籤 [m]。"""
    f = f"{src}volume={db}dB"
    if start > 0:  # 先讓旁白和現場聲帶觀眾進場，音樂晚點進來
        f += f",adelay={int(start * 1000)}:all=1,afade=t=in:st={start}:d=1"
    if tail <= 0:
        return f + "[m]"
    t = total - tail  # 主旋律在這裡淡出，殘響撐到片尾
    assert t - 1 > start, f"--music-tail {tail} 太長：影片只有 {total:.1f}s，配樂 {start}s 才進場"
    return (
        f + f",asplit[mm][mt];[mm]afade=t=out:st={t:.3f}:d={min(1.5, tail):.3f}[mf];"
        f"[mt]atrim={t - 1:.3f}:{t:.3f},asetpts=PTS-STARTPTS,afade=t=out:st=0.7:d=0.3,"
        f"apad=pad_dur={tail + 1:.3f},aecho=0.8:0.9:23|41|67|97:0.5|0.4|0.3|0.25,"
        f"aecho=0.8:0.8:400|800|1200|1600|2200:0.6|0.5|0.4|0.3|0.2,volume=4dB,apad,"
        f"adelay={int((t - 1) * 1000)}:all=1[tl];[mf][tl]amix=inputs=2:duration=first:normalize=0[m]"
    )


def spatial_eq_filter(spec):
    """組合空間深度濾鏡：highpass / lowpass / reverb / 立體聲 pan（-1.0 左聲道 ~ +1.0 右聲道）。"""
    parts = []
    if spec.get("hp"):
        parts.append(f"highpass=f={spec['hp']}")
    if spec.get("lp"):
        parts.append(f"lowpass=f={spec['lp']}")
    if spec.get("reverb"):
        parts.append("aecho=0.88:0.88:45|90:0.12|0.08")
    if spec.get("pan"):
        p = max(-1.0, min(1.0, spec["pan"]))
        parts.append(f"pan=stereo|c0={min(1.0, 1.0 - p):.3f}*c0|c1={min(1.0, 1.0 + p):.3f}*c1")
    return "".join(f"{x}," for x in parts)


def cue_chain(cue, label, src):
    """一首配樂或音效放在時間軸上：取 in–out，淡入淡出，套用空間 EQ/pan/reverb，延到 at 秒進場。"""
    d = cue["out"] - cue["in"]
    fi, fo = cue.get("fade_in", 1.5), cue.get("fade_out", 2)
    return (
        f"{src}atrim={cue['in']}:{cue['out']},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,"
        f"{spatial_eq_filter(cue)}"
        f"volume={cue.get('db', -6)}dB,afade=t=in:st=0:d={fi},afade=t=out:st={d - fo:.3f}:d={fo},"
        f"adelay={int(cue['at'] * 1000)}:all=1{label}"
    )


def mean_volume(f, a, b):
    """素材 a–b 秒的平均音量（dB），環境音用來自動補到目標音量。"""
    log = subprocess.run(
        ["ffmpeg", "-hide_banner", "-ss", f"{a}", "-t", f"{b - a}", "-i", str(f), "-vn",
         "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    ).stderr
    m = re.search(r"mean_volume: (-?[\d.]+) dB", log)
    return float(m.group(1)) if m else -91.0


def loudness(f):
    log = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(f), "-af", "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    ).stderr
    num = r"(-?[\d.]+|-inf)"  # 整支沒聲音時是 -inf
    return float(re.findall(rf"I:\s+{num} LUFS", log)[-1]), float(re.findall(rf"Peak:\s+{num} dBFS", log)[-1])


def loudness_gain(lufs, peak, target=-15.0, ceiling=-1.0):
    """把整體響度補到 target，但峰值不能超過 ceiling；已經在 -16 到 -14 之間就不動。"""
    if -16 <= lufs <= -14:
        return 0.0
    return round(min(target - lufs, ceiling - peak), 1)


def normalize_loudness(f):
    """成片響度不對就自動補正（只重壓音訊，畫面直接 copy 保留 BT.709）。整支加同一個音量，安靜的地方不會被另外拉大；超過峰值的瞬間用 limiter 壓。"""
    lufs, peak = loudness(f)
    if lufs <= -70 or (-16 <= lufs <= -14 and peak <= -1.0):  # -70 是 EBU R128 的靜音門檻
        return
    tmp = f.with_name(f.stem + "_loud" + f.suffix)
    gain = loudness_gain(lufs, peak)
    af = f"volume={gain}dB"
    if not -16 <= lufs + gain <= -14 or peak + gain > -1.0:  # 升到 192k 再壓，取樣點之間的峰值也壓得到；0.79 = -2 dB，留 1 dB 給 AAC
        full = 0.0 if -16 <= lufs <= -14 else -15.0 - lufs
        af = f"volume={full:.1f}dB,aresample=192000,alimiter=limit=0.79:level=false:attack=5:release=80,aresample=48000"
    run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", f, "-c:v", "copy",
        "-af", af,
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", tmp,
    ])
    tmp.replace(f)
    l2, p2 = loudness(f)
    print(f"響度 {lufs:.1f} LUFS → {l2:.1f} LUFS（Peak {p2:.1f} dBFS）", file=sys.stderr)


def duck_filter(d, ramp=0.15):
    """在 start–end 之間把配樂壓低 db，頭尾各用 ramp 秒漸變，不會突然斷掉。"""
    r = min(ramp, (d["end"] - d["start"]) / 2)
    k = f"clip(min((t-{d['start']})/{r:.3f},({d['end']}-t)/{r:.3f}),0,1)"
    return f",volume='1-{1 - 10 ** (d['db'] / 20):.4f}*{k}':eval=frame"


def leveled(c, project):
    """配樂用 level 指定平均音量（dB），不同歌響度不同，自動補到一致。"""
    c = {**c, "path": resolve(c["src"], project)}
    if "level" in c:
        c["db"] = round(c["level"] - mean_volume(c["path"], c["in"], c["out"]), 1)
    return c


def amb_sfx(s, project):
    s = {**s, "path": resolve(s["src"], project)}
    if "amb" in s:  # 借來的環境音也照目標音量自動補正
        s["db"] = round(s["amb"] - mean_volume(s["path"], s.get("in", 0), s["out"]), 1)
    return s


def ambience_segments(ab, project, total):
    """環境音底床 → 一或多段 sfx。dur 比素材長時循環，接縫交疊淡化；沒給 dur / out 就播到素材或影片結束。"""
    bed = {"at": 0.0, "in": 0.0, "db": -18, "fi": 1.5, "fo": 1.8, "lp": 3200, "hp": 60,
           **ab, "path": resolve(ab["src"], project)}
    src_len = int(duration(bed["path"]) * 100) / 100
    t, start = bed["at"], bed["in"]
    end = min(total, t + (ab["dur"] if "dur" in ab else min(ab.get("out", src_len), src_len) - start))
    if end <= t:
        return []
    fi, fo = bed["fi"], bed["fo"]
    edge, cross = min(0.35, src_len / 8), min(1.0, src_len / 4)  # edge：跳過素材頭尾自帶的淡入淡出
    if start + end - t > src_len:
        fo = min(fo, src_len / 2 - edge)
    segs = []
    while True:
        left = end - t
        last = start + left <= src_len + 1e-6
        d = left if last else max(src_len - edge, (start + src_len) / 2) - start
        if not last and left - d < fo:  # 最後一段要放得下完整的淡出
            d = left - fo
        x = min(cross, d / 2)
        head = min(fi, d / 2)
        segs.append({**bed, "at": round(t, 3), "in": round(start, 3), "out": round(start + d, 3),
                     "fi": round(head, 3), "fo": round(min(fo, d - head) if last else x, 3)})
        if last:
            return segs
        t, start, fi = t + d - x, edge, x


def cmd_stems(a):
    src = Path(a.input).resolve()
    if a.out:
        out = Path(a.out).resolve()
    elif (ROOT / "library") in src.parents:  # library/ 唯讀，分出來的音軌要放到專案裡
        sys.exit("library/ 是唯讀的，請加 --out 指到專案的 work/，例如 --out projects/xxx/work")
    else:
        out = workdir(src)
    dest = out / f"{src.stem}_stems"
    tmp = out / "_demucs_tmp"
    cmd = [sys.executable, "-m", "demucs", "-n", a.model, "-d", "cuda", "-o", tmp, "--filename", "{stem}.{ext}", src]
    if a.two:
        cmd[3:3] = ["--two-stems", a.two]
    run(cmd)
    shutil.rmtree(dest, ignore_errors=True)
    shutil.move(str(tmp / a.model), str(dest))  # demucs 會多包一層模型名稱資料夾
    tmp.rmdir()
    for f in sorted(dest.glob("*.wav")):
        print(f"{f}（{duration(f):.1f}s）")


def detect_beats(src, min_gap=0.45, top_accents=12, sr=16000, hop=320):
    """偵測音檔節拍（BPM）、強拍時間點與段落能量轉折點（純 FFmpeg + NumPy，零額外重套件）。"""
    import numpy as np

    src = Path(src).resolve()
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(src), "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
        capture_output=True, check=True,
    )
    y = np.frombuffer(proc.stdout, dtype=np.float32)
    dur = len(y) / sr
    if len(y) < hop * 4:
        return {"source": str(src), "duration_s": round(dur, 2), "bpm": 0.0, "beats": [], "accents": []}

    n_frames = len(y) // hop
    frames = y[: n_frames * hop].reshape(n_frames, hop)
    rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12)
    onset = np.maximum(0.0, np.diff(rms, prepend=rms[0]))
    hop_s = hop / sr

    # Local-maximum peak picking on onset envelope
    thr = float(np.mean(onset) + 1.2 * np.std(onset))
    min_dist = max(1, int(round(min_gap / hop_s)))
    beats = []
    last_i = -min_dist
    for i in range(1, len(onset) - 1):
        if onset[i] > thr and onset[i] >= onset[i - 1] and onset[i] >= onset[i + 1]:
            if i - last_i >= min_dist:
                beats.append((round(i * hop_s, 3), float(onset[i])))
                last_i = i
            elif beats and onset[i] > beats[-1][1]:
                beats[-1] = (round(i * hop_s, 3), float(onset[i]))
                last_i = i

    # Estimate BPM via onset autocorrelation in [65, 175] BPM
    bpm = 0.0
    o0 = onset - np.mean(onset)
    if float(np.dot(o0, o0)) > 1e-9:
        ac = np.correlate(o0, o0, mode="full")[len(o0) - 1 :]
        lo = max(1, int(round((60.0 / 175.0) / hop_s)))
        hi = min(len(ac) - 1, int(round((60.0 / 65.0) / hop_s)))
        if hi > lo:
            lag = lo + int(np.argmax(ac[lo : hi + 1]))
            bpm = round(60.0 / (lag * hop_s), 1)

    # Top energy accents (good candidates for chapter transitions / beat drops)
    ranked = sorted(beats, key=lambda x: x[1], reverse=True)
    accents = []
    for t, strength in ranked:
        if all(abs(t - a) >= 3.0 for a in accents):
            accents.append(t)
        if len(accents) >= top_accents:
            break
    accents.sort()

    return {
        "source": str(src),
        "duration_s": round(dur, 2),
        "bpm": bpm,
        "beat_count": len(beats),
        "accents": accents,
        "beats": [t for t, _ in beats],
    }


def cmd_beats(a):
    res = detect_beats(a.input, min_gap=a.min_gap, top_accents=a.accents)
    if a.out:
        out = Path(a.out).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已寫出節拍分析：{out}")
    print(f"音長 {res['duration_s']}s｜估計 BPM：{res['bpm']}｜偵測拍點：{res['beat_count']} 個")
    print("建議重音落點（章節轉場／卡點參考）：", ", ".join(f"{t:.2f}s" for t in res["accents"]))
