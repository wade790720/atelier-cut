"""NLE timeline exporters: DaVinci Resolve (FCPXML 1.9) and Jianying Pro drafts."""
import json
import xml.etree.ElementTree as ET
from pathlib import Path

from .audio import amb_sfx, ambience_segments, leveled, mean_volume
from .common import IMAGE, MEDIA, SPEC, duration, resolve, run
from .components import load_edit
from .qa import timeline
from .render import focus_place


def cmd_fcpxml(a):
    """將 work/edit.json 匯出為 FCPXML 1.9 時間軸，可直接 1 鍵匯入 DaVinci Resolve（免費版 / Studio 皆支援）。"""
    edit = Path(a.edit).resolve()
    project = edit.parent.parent
    e = load_edit(edit)
    w, h = SPEC[e["type"]]
    fps = int(e.get("fps", 30))
    fr = lambda s: f"{round(s * fps)}/{fps}s"

    root = ET.Element("fcpxml", version="1.9")
    res = ET.SubElement(root, "resources")
    ET.SubElement(res, "format", id="r1", name=f"FFVideoFormat{h}p{fps}", frameDuration=f"1/{fps}s", width=str(w), height=str(h))

    assets, aid = {}, 2

    def get_asset(path_str):
        nonlocal aid
        p = resolve(path_str, project).resolve()
        if p not in assets:
            rid = f"r{aid}"
            aid += 1
            d = 10.0 if p.suffix.lower() in IMAGE else duration(p)
            ET.SubElement(
                res, "asset", id=rid, name=p.name, src=p.as_uri(), start="0s", duration=fr(d),
                hasVideo="0" if p.suffix.lower() in {".mp3", ".wav", ".m4a"} else "1", hasAudio="1",
            )
            assets[p] = rid
        return assets[p], p

    lib = ET.SubElement(root, "library")
    ev = ET.SubElement(lib, "event", name=project.name)
    proj = ET.SubElement(ev, "project", name=f"{project.name}_Resolve")
    tl = timeline(e, project)
    total_dur = sum(d for *_, d, _ in tl)
    seq = ET.SubElement(proj, "sequence", format="r1", duration=fr(total_dur), tcStart="0s", tcFormat="NDF")
    spine = ET.SubElement(seq, "spine")

    for c, t0, d, fs in tl:
        rid, p = get_asset(c["src"] if "src" in c else c["stack"][0])
        clip = ET.SubElement(
            spine, "asset-clip", name=p.stem, ref=rid, offset=fr(t0),
            start=fr(0 if p.suffix.lower() in IMAGE else c["in"]), duration=fr(d),
        )
        if c.get("speed", 1) != 1:
            tm = ET.SubElement(clip, "timeMap")
            ET.SubElement(tm, "timept", time="0s", value="0s", interp="linear")
            ET.SubElement(tm, "timept", time=fr(d), value=fr(c["out"] - c["in"]), interp="linear")

    for cue in e.get("music_cues", []):
        rid, p = get_asset(cue["src"])
        cd = cue["out"] - cue["in"]
        ET.SubElement(
            spine, "asset-clip", name=p.stem, ref=rid, lane="-1", offset=fr(cue["at"]),
            start=fr(cue["in"]), duration=fr(cd), role="music",
        )
    lane_ends = []  # 環境音交疊的段落各放一條 lane，從 -2 往下排（-1 是配樂）
    for s in (s for ab in e.get("ambience", []) for s in ambience_segments(ab, project, total_dur)):
        rid, p = get_asset(s["src"])
        n = next((i for i, end in enumerate(lane_ends) if end <= s["at"]), len(lane_ends))
        lane_ends[n:n + 1] = [s["at"] + s["out"] - s["in"]]
        clip = ET.SubElement(
            spine, "asset-clip", name=p.stem, ref=rid, lane=str(-2 - n), offset=fr(s["at"]),
            start=fr(s["in"]), duration=fr(s["out"] - s["in"]), role="effects",
        )
        amount = ET.SubElement(ET.SubElement(clip, "adjust-volume", amount=f"{s['db']}dB"), "param", name="amount")
        ET.SubElement(amount, "fadeIn", type="easeIn", duration=fr(s["fi"]))
        ET.SubElement(amount, "fadeOut", type="easeOut", duration=fr(s["fo"]))
    for ti in e.get("titles", []):
        if ti.get("style") in ("hero", "vertical_spine", "chapter"):
            ET.SubElement(
                spine, "marker", start=fr(ti["start"]), duration=f"1/{fps}s",
                value=f"{ti.get('kicker', '')} {ti['text']}".strip(),
            )

    out_xml = Path(a.out).resolve() if a.out else edit.parent / f"{project.name}.fcpxml"
    ET.indent(root, space="  ")
    ET.ElementTree(root).write(out_xml, encoding="utf-8", xml_declaration=True)
    print(f"DaVinci Resolve FCPXML 已匯出：{out_xml}（{len(tl)} 鏡，{total_dur:.1f}s）")


# 字卡在剪映裡的位置與字級：(y 比例, 字級, 字距)，對應 TITLE_STYLES 的每一行
JY_TEXT = {
    "hero": [(0.44, 24, 6), (0.505, 4.5, 8)],
    "chapter": [(0.425, 4, 10), (0.46, 11, 4), (0.5, 3.6, 8)],
    "line": [(0.47, 7.5, 4), (0.51, 3.8, 6)],
    "stamp": [(0.86, 4, 4)],
}


def jianying_draft_root():
    """剪映專業版草稿資料夾：從 root_meta_info.json 讀，讀不到用預設位置。"""
    meta = Path.home() / "AppData/Local/JianyingPro/User Data/Projects/com.lveditor.draft/root_meta_info.json"
    if meta.is_file():
        drafts = json.loads(meta.read_text(encoding="utf-8")).get("all_draft_store") or []
        if drafts:
            return Path(drafts[0]["draft_root_path"])
    return Path.home() / "Videos/JianyingPro Drafts"


def cover_scale(mw, mh, w, h):
    """剪映預設把素材「完整放進」畫布；回傳要放大幾倍才會「填滿」畫布。"""
    fit = min(w / mw, h / mh)
    return max(w / (mw * fit), h / (mh * fit))


def cmd_jianying(a):
    """把 edit.json 轉成剪映草稿：一段一個片段，字卡、配樂、音效各自一條軌道，在剪映裡都能拖。"""
    import pyJianYingDraft as jy
    edit = Path(a.edit).resolve()
    project = edit.parent.parent
    e = load_edit(edit)
    w, h = SPEC[e["type"]]
    S = lambda s: round(s * 1_000_000)
    tr = lambda s, d: jy.Timerange(S(s), S(d))
    root = Path(a.drafts) if a.drafts else jianying_draft_root()
    name = next(n for n in [project.name, *(f"{project.name}_{i}" for i in range(2, 100))] if not (root / n).exists())
    script = jy.DraftFolder(str(root)).create_draft(name, w, h, e.get("fps", 30), maintrack_adsorb=False)
    tracks, busy = set(), {}

    def track(kind, tname):
        if tname not in tracks:
            script.append_track(jy.TrackSpec(getattr(jy.TrackType, kind), tname))
            tracks.add(tname)
        return tname

    def free_track(kind, base, start, end):
        for n in range(1, 20):
            tname = f"{base}{n}"
            if all(end <= s or start >= e_ for s, e_ in busy.get(tname, [])):
                busy.setdefault(tname, []).append((start, end))
                return track(kind, tname)

    t = 0.0
    for c in e["clips"]:
        speed = c.get("speed", 1)
        dur = (c["out"] - c["in"]) / speed
        vol = 0.0 if c.get("mute") else 10 ** (c.get("volume_db", 0) / 20)
        if "amb" in c and "src" in c:
            vol = 10 ** ((c["amb"] - mean_volume(resolve(c["src"], project), c["in"], c["out"])) / 20)
        if "stack" in c:
            for j, s in enumerate(c["stack"]):
                m = jy.VideoMaterial(str(resolve(s, project)))
                ph = (h - 24) / 3
                k = ph / (w / m.width * m.height)
                y = (h / 2 - (j * (ph + 12) + ph / 2)) / (h / 2)
                seg = jy.VideoSegment(
                    m, tr(t + j * 0.3, dur - j * 0.3),
                    clip_settings=jy.ClipSettings(scale_x=k, scale_y=k, transform_y=y),
                )
                seg.add_animation(jy.IntroType.渐显, S(0.3))
                script.add_segment(seg, track("video", "主軌") if j == 0 else free_track("video", "疊圖", t, t + dur))
        else:
            f = resolve(c["src"], project)
            m = jy.VideoMaterial(str(f))
            img = f.suffix.lower() in IMAGE
            k = 1.0 if c.get("fit") == "blur" else cover_scale(m.width, m.height, w, h)
            cs = {}
            if c.get("focus"):
                sw, sh, x, y = focus_place(m.width, m.height, w, h, *c["focus"], c.get("zoom", 1.0))
                k = sw / (m.width * min(w / m.width, h / m.height))
                cs = {"transform_x": (x + sw / 2 - w / 2) / (w / 2), "transform_y": -(y + sh / 2 - h / 2) / (h / 2)}
            kw = {} if img else {"source_timerange": tr(c["in"], c["out"] - c["in"]), "speed": speed, "volume": vol}
            seg = jy.VideoSegment(m, tr(t, dur), clip_settings=jy.ClipSettings(scale_x=k, scale_y=k, **cs), **kw)
            if c.get("fit") == "blur" or c.get("focus"):
                seg.add_background_filling("blur", 0.375)
            if img:
                seg.add_keyframe(jy.KeyframeProperty.uniform_scale, 0, k)
                seg.add_keyframe(jy.KeyframeProperty.uniform_scale, S(dur), k * 1.08)
            if c.get("fade_in"):
                seg.add_animation(jy.IntroType.渐显, S(c["fade_in"]))
            if c.get("fade_out"):
                seg.add_animation(jy.OutroType.渐隐, S(c["fade_out"]))
            script.add_segment(seg, track("video", "主軌"))
        t = round(t + dur, 6)
    total = t

    font = jy.FontType.思源中宋
    for ti in e.get("titles", []):
        style = ti.get("style", "line")
        texts = {
            "hero": [ti["text"], ti.get("sub")],
            "chapter": [ti.get("kicker"), ti["text"], ti.get("sub")],
            "line": [ti["text"], ti.get("sub")],
            "stamp": [ti["text"]],
        }[style]
        for (y, size, space), txt in zip(JY_TEXT[style], texts):
            if not txt:
                continue
            left = style == "stamp"
            seg = jy.TextSegment(
                txt, tr(ti["start"], ti["end"] - ti["start"]), font=font,
                style=jy.TextStyle(size=size, align=0 if left else 1, letter_spacing=space),
                shadow=jy.TextShadow(alpha=0.5, diffuse=20, distance=2),
                clip_settings=jy.ClipSettings(transform_y=(0.5 - y) * 2, transform_x=-0.72 if left else 0),
            )
            seg.add_animation(jy.TextIntro.渐显, S(0.6))
            seg.add_animation(jy.TextOutro.渐隐, S(0.6))
            script.add_segment(seg, free_track("text", "日期" if left else "字卡", ti["start"], ti["end"]))

    for c in e.get("music_cues", []):
        c = leveled(c, project)
        d = c["out"] - c["in"]
        seg = jy.AudioSegment(str(c["path"]), tr(c["at"], d), source_timerange=tr(c["in"], d), volume=10 ** (c.get("db", -6) / 20))
        seg.add_fade(S(c.get("fade_in", 1.5)), S(c.get("fade_out", 2)))
        script.add_segment(seg, free_track("audio", "配樂", c["at"], c["at"] + d))
    if e.get("music"):
        mf = str(resolve(e["music"], project))
        segs = e.get("music_segments") or [[0, total]]
        start, db = e.get("music_start", 0), e.get("music_db", 0)
        for i, (s0, s1) in enumerate(segs):
            d = min(s1 - s0, total - start)
            if d <= 0:
                break
            seg = jy.AudioSegment(mf, tr(start, d), source_timerange=tr(s0, d), volume=10 ** (db / 20))
            last = i == len(segs) - 1 or start + d >= total
            seg.add_fade(S(1 if i == 0 else 2), S(max(2, e.get("music_tail", 0)) if last else 2))
            script.add_segment(seg, free_track("audio", "配樂", start, start + d))
            start += d - 2
    beds = [s for ab in e.get("ambience", []) for s in ambience_segments(ab, project, total)]
    for s in [amb_sfx(s, project) for s in e.get("sfx", [])] + beds:
        if s["path"].suffix.lower() in MEDIA - {".mp3", ".wav", ".m4a"}:
            wav = project / "work" / "jianying_audio" / f"{s['path'].stem}_{s.get('in', 0)}_{s['out']}.wav"
            wav.parent.mkdir(exist_ok=True)
            run([
                "ffmpeg", "-y", "-v", "error", "-ss", s.get("in", 0), "-t", s["out"] - s.get("in", 0),
                "-i", s["path"], "-vn", "-ac", "2", "-ar", "48000", wav,
            ])
            s = {**s, "path": wav, "out": s["out"] - s.get("in", 0), "in": 0}
        m = jy.AudioMaterial(str(s["path"]))
        if "out" in s:
            d = s["out"] - s.get("in", 0)
            seg = jy.AudioSegment(m, tr(s["at"], d), source_timerange=tr(s.get("in", 0), d), volume=10 ** (s["db"] / 20))
            seg.add_fade(S(s.get("fi", s.get("fade", 0.5))), S(s.get("fo", s.get("fade", 0.5))))
            script.add_segment(seg, free_track("audio", "環境音", s["at"], s["at"] + d))
            continue
        d = min(m.duration / 1_000_000, total - s["at"])
        seg = jy.AudioSegment(m, jy.Timerange(S(s["at"]), min(S(d), m.duration)), volume=10 ** (s.get("db", -6) / 20))
        script.add_segment(seg, free_track("audio", "音效", s["at"], s["at"] + d))

    lb = e.get("letterbox")
    if lb:
        script.add_effect(jy.VideoSceneEffectType.电影感画幅, tr(0, lb["open"][1]), track("effect", "黑邊開場"))
        script.add_effect(jy.VideoSceneEffectType.电影感画幅, tr(lb["close"][0], total - lb["close"][0]), track("effect", "黑邊片尾"))
    script.save()
    print(f"剪映草稿：{root / name}（{total:.1f}s）")
    print("沒有帶過去的：逐段調色（match_color）、LUT、顆粒、音效的 EQ／殘響／左右聲像。在剪映裡加濾鏡或調節即可。")
