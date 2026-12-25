"""Video rendering, color matching, focus placement, and final export pipeline."""
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from .audio import amb_sfx, ambience_segments, cue_chain, duck_filter, leveled, mean_volume, music_chain, normalize_loudness, spatial_eq_filter
from .common import (
    BT709_SCALE,
    BT709_SETPARAMS,
    ENC,
    IMAGE,
    ROOT,
    SCENE_GRADES,
    SPEC,
    _media_info,
    duration,
    find_lut,
    probe,
    resolve,
    run,
    version_suffix,
)
from .components import load_edit
from .qa import cmd_lint, cmd_review, gate
from .titles import hollow_settle, make_animated_title, make_hollow_title, make_title, remotion_render


GLUE = ",acompressor=threshold=-18dB:ratio=2.2:attack=25:release=250:makeup=1"  # 多首配樂壓成同一個空間


def color_stats(f, t):
    """單格的平均亮度、飽和度、色偏（8-bit YUV）。"""
    loop = ["-loop", "1"] if f.suffix.lower() in IMAGE else []
    log = subprocess.run(
        ["ffmpeg", "-hide_banner", "-ss", f"{t}", *loop, "-i", str(f), "-frames:v", "2", "-vf",
         "scale=320:-2,format=yuv420p,signalstats,metadata=print", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    ).stderr
    return {k: float(re.search(rf"signalstats\.{k}=([\d.]+)", log).group(1)) for k in ("YAVG", "SATAVG", "UAVG", "VAVG")}


def match_filter(s, ref, amount=0.6):
    """把一段素材往整支片的中位數拉近：曝光（gamma）、飽和度、色偏只修一部分，保留原本的氣氛。"""
    g = max(0.8, min(1.35, (ref["YAVG"] / max(s["YAVG"], 1)) ** (0.5 * amount)))
    sat = max(0.7, min(1.25, (ref["SATAVG"] / max(s["SATAVG"], 1)) ** (0.7 * amount)))
    du, dv = (s["UAVG"] - 128) * 0.5 * amount, (s["VAVG"] - 128) * 0.5 * amount
    return f"eq=gamma={g:.3f}:saturation={sat:.3f},lutyuv=u='val-({du:.1f})':v='val-({dv:.1f})'"


def focus_place(mw, mh, w, h, fx, fy, zoom=1.0):
    """照片的 (fx, fy) 這一點盡量對齊畫面正中央，但不露出照片邊緣（zoom < 1 才會露邊，由模糊背景補）。"""
    k = max(w / mw, h / mh) * zoom
    sw, sh = round(mw * k / 2) * 2, round(mh * k / 2) * 2
    clamp = lambda v, lo: min(0, max(lo, v)) if lo <= 0 else v
    return sw, sh, clamp(round(w / 2 - fx * sw), w - sw), clamp(round(h / 2 - fy * sh), h - sh)


def clip_inputs(c, f, dur):
    """一段素材的 ffmpeg 輸入參數。照片以 30fps 迴圈，影片照 speed 換算原片要讀多長。"""
    if f.suffix.lower() in IMAGE:
        return ["-loop", "1", "-framerate", "30", "-t", f"{dur}", "-i", f]
    return ["-ss", f"{c['in']}", "-t", f"{dur * c.get('speed', 1)}", "-i", f]


def cmd_export(a):
    w, h = SPEC[a.type]
    src = Path(a.input).resolve()
    if a.out:
        dest = Path(a.out).resolve()
    elif src.parent.name == "work":  # 專案內 → out/
        dest = src.parent.parent / "out" / f"final_{a.type}{version_suffix(getattr(a, 'version', None))}.mp4"
        dest.parent.mkdir(exist_ok=True)
    else:
        dest = src.with_name(src.stem + f"_final_{a.type}.mp4")
    hold = dest.parent.parent / "work" if dest.parent.name == "out" else dest.parent
    hold.mkdir(exist_ok=True)
    held = hold / f"未過關_{dest.name}"
    total = duration(src)
    vf = f"scale={w}:{h}:force_original_aspect_ratio=increase:{BT709_SCALE},crop={w}:{h},setsar=1"
    if a.lut:  # 字幕之前套色，字幕才不會被染色
        lut = find_lut(a.lut).as_posix().replace(":", "\\:")
        s = max(0.0, min(1.0, a.lut_strength))
        print(f"LUT：{find_lut(a.lut).name}，強度 {s:.0%}", file=sys.stderr)
        vf += (
            f",lut3d=file='{lut}'" if s == 1 else
            f",split[o][g];[g]lut3d=file='{lut}'[l];[l][o]blend=all_mode=normal:all_opacity={s}"
        )
    if getattr(a, "grain", 0):
        vf += f",vignette=angle=PI/5,noise=alls={a.grain}:allf=t"
    cwd = None
    if a.srt:
        srt = Path(a.srt).resolve()
        cwd = srt.parent
        size, margin = (14, 90) if a.type == "S" else (18, 30)
        style = (
            f"FontName={a.font},FontSize={size},PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
            f"BorderStyle=1,Outline=2,Shadow=0,Alignment=2,MarginV={margin}"
        )
        fonts = (ROOT / "library" / "fonts").as_posix().replace(":", "\\:")
        vf += f",subtitles='{srt.name}':fontsdir='{fonts}':force_style='{style}'"
    cmd, fc, n = ["ffmpeg", "-y", "-hide_banner", "-i", src], [f"[0:v]{vf},format=yuv420p[v0]"], 1
    vcur = "[v0]"

    # 安全漏光 / Film Burn 疊加：必須在 planar gbrp 空間做 screen，否則 YUV 下會變螢光洋紅
    burns = getattr(a, "film_burns", None) or []
    if burns:
        fc.append(f"{vcur}format=gbrp[v_gbr0]")
        vcur = "[v_gbr0]"
        for idx, fb in enumerate(burns):
            fb_p = Path(fb["path"]) if "path" in fb else resolve(fb["src"], src.parent.parent)
            fb_d = duration(fb_p)
            at, op = fb["at"], fb.get("opacity", 0.8)
            cmd += ["-i", fb_p]
            mi = _media_info(fb_p)
            turn = "transpose=1," if (mi["w"] > mi["h"]) != (w > h) else ""  # 素材方向和成片不同才轉
            fc.append(
                f"[{n}:v]{turn}scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
                f"fps=30,format=gbrp,setpts=PTS-STARTPTS+{at}/TB[fb{idx}];"
                f"{vcur}[fb{idx}]blend=all_mode=screen:all_opacity={op}:eof_action=pass:"
                f"enable='between(t,{at:.3f},{at + fb_d:.3f})'[vfb{idx}]"
            )
            vcur, n = f"[vfb{idx}]", n + 1
        fc.append(f"{vcur}format=yuv420p[v_postfb]")
        vcur = "[v_postfb]"

    anim_clean = []
    for k, t in enumerate(getattr(a, "titles", None) or []):
        d = t["end"] - t["start"]
        if t.get("style") == "vertical_spine" or (t.get("animate") and t.get("style") != "stamp"):  # 直排只有動態版
            mov = src.parent / f"_title_anim{k}.mov"
            make_animated_title(t, w, h, 30, mov)
            anim_clean.append(mov)
            cmd += ["-i", mov]
            fc.append(
                f"[{n}:v]format=rgba,setpts=PTS-STARTPTS+{t['start']}/TB[t{k}];"
                f"{vcur}[t{k}]overlay=0:0:eof_action=pass:enable='between(t,{t['start']},{t['end']})'[vt{k}]"
            )
        else:
            png = src.parent / f"_title{k}.png"
            make_title(t, w, h, png)
            fd = min(0.6, d / 3)
            cmd += ["-loop", "1", "-framerate", "30", "-t", f"{d}", "-i", png]
            x_expr = f"if(lt(t-{t['start']},0.55),-14*pow(1-(t-{t['start']})/0.55,3),0)" if t.get("slide") else "0"
            fc.append(
                f"[{n}:v]format=rgba,fade=in:st=0:d={fd}:alpha=1,fade=out:st={d - fd:.3f}:d={fd}:alpha=1,"
                f"setpts=PTS-STARTPTS+{t['start']}/TB[t{k}];"
                f"{vcur}[t{k}]overlay=x='{x_expr}':y=0:eof_action=pass:enable='between(t,{t['start']},{t['end']})'[vt{k}]"
            )
        vcur, n = f"[vt{k}]", n + 1

    for o in getattr(a, "overlays", None) or []:
        if o["comp"] == "HollowTitle":
            mov = src.parent / f"_title_hollow{n}.mov"
            make_hollow_title(o, w, h, 30, mov)
            anim_clean.append(mov)
            fc.append(f"{vcur}{hollow_settle(o)}[hs{n}]")
            vcur = f"[hs{n}]"
        else:
            mov = remotion_render(o, a.type, src.parent / "_remotion")
        cmd += ["-i", mov]
        fc.append(
            f"[{n}:v]format=yuva420p,setpts=PTS-STARTPTS+{o['start']}/TB[o{n}];"
            f"{vcur}[o{n}]overlay=0:0:eof_action=pass[vo{n}]"
        )
        vcur, n = f"[vo{n}]", n + 1

    vlast = vcur
    lb = getattr(a, "letterbox", None)
    if lb:
        bh, (o1, o2), (c1, c2) = lb["h"], lb["open"], lb["close"]
        kexpr = (
            f"(if(lt(t,{o1}),1,if(lt(t,{o2}),1-(t-{o1})/{o2 - o1},0))"
            f"+if(lt(t,{c1}),0,if(lt(t,{c2}),(t-{c1})/{c2 - c1},1)))"
        )
        fc.append(
            f"color=black:s={w}x{bh}:r=30:d={total}[bar];[bar]split[bt][bb];"
            f"{vlast}[bt]overlay=0:'-{bh}*(1-{kexpr})':shortest=1[vb];"
            f"[vb][bb]overlay=0:'H-{bh}*{kexpr}':shortest=1,format=yuv420p,{BT709_SETPARAMS}[vout]"
        )
    else:
        fc.append(f"{vlast}format=yuv420p,{BT709_SETPARAMS}[vout]")

    duck = "".join(duck_filter(d) for d in getattr(a, "ducks", None) or [])
    cues = getattr(a, "music_cues", None)
    if cues:
        for i, c in enumerate(cues):
            cmd += ["-i", c["path"]]
            fc.append(cue_chain(c, f"[mc{i}]", f"[{n}:a]"))
            n += 1
        fc.append(  # 先墊一軌靜音，否則第一首的延後進場會被 amix 吃掉
            f"anullsrc=r=48000:cl=stereo,atrim=0:{total:.3f}[mc];[mc]"
            + "".join(f"[mc{i}]" for i in range(len(cues))) + f"amix=inputs={len(cues) + 1}:normalize=0,"
            f"apad,atrim=0:{total:.3f}{duck}{GLUE if getattr(a, 'music_glue', False) else ''}[m];[0:a]asplit[vo][sc];"
            f"[m][sc]sidechaincompress=threshold=0.1:ratio=6:attack=20:release=500[md];"
            f"[vo][md]amix=inputs=2:duration=first:normalize=0[a0]"
        )
    elif a.music:
        segs = getattr(a, "music_segments", None)
        m = n
        cmd += (["-i", Path(a.music).resolve()] if segs else ["-stream_loop", "-1", "-i", Path(a.music).resolve()])
        n += 1
        msrc = f"[{m}:a]"
        if segs:
            fc.append(f"[{m}:a]asplit={len(segs)}" + "".join(f"[ms{i}]" for i in range(len(segs))))
            for i, (s0, s1) in enumerate(segs):
                fc.append(f"[ms{i}]atrim={s0}:{s1},asetpts=PTS-STARTPTS[mg{i}]")
            lab = "[mg0]"
            for i in range(1, len(segs)):
                fc.append(f"{lab}[mg{i}]acrossfade=d=2:c1=qsin:c2=qsin[mx{i}]")
                lab = f"[mx{i}]"
            msrc = lab
        fc.append(
            f"{music_chain(a.music_db, a.music_start, a.music_tail, total, msrc)[:-3]}{duck}[m];[0:a]asplit[vo][sc];"
            f"[m][sc]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[md];"
            f"[vo][md]amix=inputs=2:duration=first:normalize=0[a0]"
        )
    else:
        fc.append("[0:a]anull[a0]")

    sfx = getattr(a, "sfx", None) or []
    for k, s in enumerate(sfx):
        cmd += ["-i", s["path"]]
        cut = ""
        if "out" in s:
            d = s["out"] - s.get("in", 0)
            fi, fo = s.get("fi", s.get("fade", 0.5)), s.get("fo", s.get("fade", 0.5))
            cut = (
                f"atrim={s.get('in', 0)}:{s['out']},asetpts=PTS-STARTPTS,"
                f"afade=t=in:st=0:d={fi}:curve=qsin,afade=t=out:st={max(0.0, d - fo):.3f}:d={fo}:curve=qsin,"
            )
        fc.append(
            f"[{n}:a]{cut}aresample=48000,aformat=channel_layouts=stereo,{spatial_eq_filter(s)}volume={s.get('db', -6)}dB,"
            f"adelay={int(max(0.0, s['at']) * 1000)}:all=1[s{k}]"
        )
        n += 1
    fc.append(
        f"[a0]{''.join(f'[s{k}]' for k in range(len(sfx)))}amix=inputs={len(sfx) + 1}:duration=first:"
        f"normalize=0[aout]" if sfx else "[a0]anull[aout]"
    )
    script = src.parent / "_export_filter.txt"
    script.write_text(";".join(fc), encoding="utf-8")
    run([*cmd, "-/filter_complex", script, "-map", "[vout]", "-map", "[aout]", *ENC, "-maxrate", "16M", "-bufsize", "32M", held], cwd=cwd)
    script.unlink()
    for png in src.parent.glob("_title*.png"):
        png.unlink()
    for mov in anim_clean:
        if mov.exists():
            mov.unlink()
    normalize_loudness(held)
    if not gate(held, a.type):
        sys.exit(f"沒過關，沒有輸出到 {dest}（舊檔沒動）。這次的檔留在 {held}")
    held.replace(dest)
    print(dest)


def export_edit(e, project, tmp, edit):
    if (
        e.get("srt") or e.get("music") or e.get("music_cues") or e.get("lut") or e.get("titles")
        or e.get("sfx") or e.get("ambience") or e.get("overlays") or e.get("film_burns")
    ):
        cmd_export(SimpleNamespace(
            input=tmp, type=e["type"], out=None, font=e.get("font", "Microsoft JhengHei"),
            srt=e.get("srt") and resolve(e["srt"], project),
            music=e.get("music") and resolve(e["music"], project),
            music_db=e.get("music_db", -16), music_start=e.get("music_start", 0),
            music_tail=e.get("music_tail", 0), music_segments=e.get("music_segments"),
            lut=e.get("lut"), lut_strength=e.get("lut_strength", 0.7),
            grain=e.get("grain", 0), titles=e.get("titles"), letterbox=e.get("letterbox"),
            film_burns=e.get("film_burns"),
            music_cues=[{**leveled(c, project), "reverb": c.get("reverb", e.get("music_glue", False))}
                        for c in e.get("music_cues", [])],
            music_glue=e.get("music_glue", False),
            sfx=[amb_sfx(s, project) for s in e.get("sfx", [])]
            + [s for ab in e.get("ambience", []) for s in ambience_segments(ab, project, duration(tmp))],
            version=e.get("version"), ducks=e.get("ducks"), overlays=e.get("overlays"),
        ))
    cmd_review(SimpleNamespace(edit=edit, video=None))


def cmd_render(a):
    edit = Path(a.edit).resolve()
    project = edit.parent.parent
    e = load_edit(edit)
    found = cmd_lint(SimpleNamespace(edit=edit))
    if not getattr(a, "export_only", False) and any(rid == "SCHEMA" for rid, *_ in found):
        sys.exit("edit.json 有結構錯誤，修好再 render")
    w, h = SPEC[e["type"]]
    tmp = project / "work" / "render.mp4"
    if getattr(a, "export_only", False):
        assert tmp.exists(), "還沒有 work/render.mp4，先完整 render 一次"
        return export_edit(e, project, tmp, edit)
    fps = e.get("fps", 30)
    cmd, parts, k = ["ffmpeg", "-y", "-hide_banner"], [], 0
    srcs = [[resolve(s, project) for s in (c["stack"] if "stack" in c else [c["src"]])] for c in e["clips"]]
    for c, fs in zip(e["clips"], srcs):
        for f in fs:
            assert f.exists(), f"找不到素材：{f}"
    stats = {}
    if e.get("match_color") or e.get("scene_grade"):
        for c, fs in zip(e["clips"], srcs):
            for f in fs:
                stats[(f, c["in"])] = color_stats(f, 0 if f.suffix.lower() in IMAGE else c["in"] + (c["out"] - c["in"]) / 2)
        if e.get("match_color"):
            ref = {key: sorted(s[key] for s in stats.values())[len(stats) // 2] for key in ("YAVG", "SATAVG", "UAVG", "VAVG")}
            print("全片色彩基準：", ref, file=sys.stderr)

    def _auto_scene(s):
        if s["YAVG"] < 72:
            return "night_neon"
        if s["UAVG"] > 134 and s["VAVG"] < 126:
            return "sky_ocean"
        if s["VAVG"] > 132:
            return "indoor_warm"
        return "daylight_travel"

    def fix(f, c):
        if c.get("grade") in SCENE_GRADES:
            return "," + SCENE_GRADES[c["grade"]]
        if e.get("scene_grade"):
            return "," + SCENE_GRADES[_auto_scene(stats[(f, c["in"])])]
        if e.get("match_color"):
            return "," + match_filter(stats[(f, c["in"])], ref)
        return ""

    cover = f"scale={w}:{h}:force_original_aspect_ratio=increase:{BT709_SCALE},crop={w}:{h},setsar=1,format=yuv420p"
    wipes = 0
    for i, (c, fs) in enumerate(zip(e["clips"], srcs)):
        speed = c.get("speed", 1)
        dur = (c["out"] - c["in"]) / speed
        nxt = e["clips"][i + 1] if i + 1 < len(e["clips"]) else {}
        ext = nxt.get("wipe_in", 0)  # 下一段要柔邊掃進來：這段多演 ext 秒墊在底下，剪接點和總長都不變
        vdur = dur + ext
        assert dur > 0, f"第 {i + 1} 段 out 要大於 in：{c}"
        frames = round(dur * fps)
        if "stack" in c:
            ph = (h - 24) // 3
            parts.append(f"color=black:s={w}x{h}:r={fps}:d={vdur},format=yuv420p[bg{i}]")
            last = f"[bg{i}]"
            for j, f in enumerate(fs):
                cmd += clip_inputs(c, f, vdur)
                parts.append(
                    f"[{k}:v]scale={w}:{ph}:force_original_aspect_ratio=increase:{BT709_SCALE},crop={w}:{ph},setsar=1"
                    f"{fix(f, c)},format=rgba,fade=in:st={j * 0.3}:d=0.3:alpha=1[p{i}_{j}];"
                    f"{last}[p{i}_{j}]overlay=0:{j * (ph + 12)}:shortest=1[st{i}_{j}]"
                )
                last, k = f"[st{i}_{j}]", k + 1
            parts.append(f"{last}fps={fps},scale={w}:{h}:{BT709_SCALE},format=yuv420p[vc{i}]")
        else:
            f = fs[0]
            cmd += clip_inputs(c, f, vdur)
            if f.suffix.lower() in IMAGE:
                push = (
                    f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase:{BT709_SCALE},crop={w * 2}:{h * 2},"
                    f"zoompan=z='1+0.08*on/{frames}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s={w}x{h}:fps={fps},"
                    f"scale={w}:{h}:{BT709_SCALE},format=yuv420p"
                )
                blur_bg = f"[{k}:v]split[bb{i}][ff{i}];[bb{i}]{cover},boxblur=40:2,eq=brightness=-0.12[bgb{i}];"
                if c.get("fit") == "blur":
                    parts.append(f"{blur_bg}[ff{i}]scale={w}:-2:{BT709_SCALE}{fix(f, c)}[fg{i}];[bgb{i}][fg{i}]overlay=0:(H-h)/2,{push}[vc{i}]")
                elif c.get("focus"):
                    mi = _media_info(f)
                    sw, sh, x, y = focus_place(mi["w"], mi["h"], w, h, *c["focus"], c.get("zoom", 1.0))
                    parts.append(f"{blur_bg}[ff{i}]scale={sw}:{sh}:{BT709_SCALE}{fix(f, c)}[fg{i}];[bgb{i}][fg{i}]overlay={x}:{y},{push}[vc{i}]")
                else:
                    parts.append(f"[{k}:v]{push}{fix(f, c)}[vc{i}]")
            else:
                pts = f",setpts=(PTS-STARTPTS)/{speed}"  # 原速也要歸零，否則有些素材會晚一格，整支越差越多
                hold = f",tpad=stop_mode=clone:stop_duration={ext}" if ext else ""  # 素材不夠長就停在最後一格
                parts.append(f"[{k}:v]{cover}{pts}{fix(f, c)},fps={fps}{hold},trim=duration={vdur}[vc{i}]")
            k += 1
        fades = "".join([
            f",fade=in:st=0:d={c['fade_in']}" if c.get("fade_in") else "",
            f",fade=in:st=0:d={c['vfade_in']}" if c.get("vfade_in") else "",
            f",fade=in:st=0:d={c['flash']}:color=white" if c.get("flash") else "",
            f",fade=out:st={dur - c['fade_out']:.3f}:d={c['fade_out']}" if c.get("fade_out") else "",
        ])
        head = f"[vc{i}]"
        if ext:
            parts.append(f"[vc{i}]split[vm{i}][vt{i}];[vm{i}]trim=duration={dur}[vh{i}];"
                         f"[vt{i}]trim=start={dur},setpts=PTS-STARTPTS,setsar=1,format=yuv420p,fps={fps},settb=AVTB[tail{i}]")
            head = f"[vh{i}]"
        wipe = c.get("wipe_in")
        if wipe:  # 方向一次左上、一次右下，不會整支都往同一邊掃（R24）
            wipes += 1
            parts.append(f"{head}setsar=1,format=yuv420p,fps={fps},settb=AVTB[vn{i}];"
                         f"[tail{i - 1}][vn{i}]xfade=transition={'diagtl' if wipes % 2 else 'diagbr'}:duration={wipe}:offset=0[vw{i}]")
            head = f"[vw{i}]"
        parts.append(f"{head}setsar=1,format=yuv420p{fades},{BT709_SETPARAMS}[v{i}]")
        f = fs[0]
        audio = (
            "stack" not in c and f.suffix.lower() not in IMAGE and speed == 1
            and (not c.get("mute") or "amb" in c)
            and any(s["codec_type"] == "audio" for s in probe(f)["streams"])
        )
        if audio and "amb" in c:
            c = {**c, "volume_db": round(c["amb"] - mean_volume(f, c["in"], c["out"]), 1)}
        afade = "".join([
            f",afade=in:st=0:d={c['fade_in']}" if c.get("fade_in") else "",
            f",afade=in:st=0:d={c['afade_in']}" if c.get("afade_in") else "",
            f",afade=out:st={dur - c['fade_out']:.3f}:d={c['fade_out']}" if c.get("fade_out") else "",
        ])
        parts.append(
            f"[{k - 1}:a]aresample=48000,aformat=channel_layouts=stereo,volume={c.get('volume_db', 0)}dB,"
            f"atrim=duration={dur}{afade}[a{i}]" if audio else f"anullsrc=r=48000:cl=stereo,atrim=0:{dur}[a{i}]"
        )
    n = len(e["clips"])
    fc = ";".join(parts) + ";" + "".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[v][a]"
    work = project / "work"
    script = work / "_render_filter.txt"
    script.write_text(fc, encoding="utf-8")
    run([*cmd, "-/filter_complex", script, "-map", "[v]", "-map", "[a]", *ENC, tmp])
    script.unlink()
    print(f"接片完成：{tmp}（{duration(tmp):.1f}s）")
    export_edit(e, project, tmp, edit)
