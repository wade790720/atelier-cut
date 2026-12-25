"""Automated regression test suite for Atelier Cut core modules."""
import json
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from atelier.audio import (
    ambience_segments, cue_chain, detect_beats, keep_segments, loudness, loudness_gain, normalize_loudness, spatial_eq_filter, srt_time,
)
from atelier.cli import main, selftest
from atelier.common import ROOT as ATELIER_ROOT, duration, map_text_for_font, workdir
from atelier.nle import cmd_fcpxml
from atelier import qa
from atelier.qa import validate_edit_schema
from atelier.render import cmd_render
from atelier.sfx_gen import SFX_PRESETS, generate_sfx
from atelier.titles import TITLE_STYLES, make_hollow_title, make_title
from atelier.workspace import clean_project, detect_cuts


class TestAtelierCore(unittest.TestCase):
    def test_builtin_selftest(self):
        selftest()

    def test_edit_schema_validation(self):
        # Missing type and empty clips
        errs = validate_edit_schema({"type": "X", "clips": []})
        self.assertTrue(any("type" in e for e in errs))
        self.assertTrue(any("clips" in e for e in errs))

        # Invalid clip time range & speed
        errs2 = validate_edit_schema({
            "type": "S",
            "clips": [{"src": "raw/a.mp4", "in": 5, "out": 2, "speed": 0}],
            "titles": [{"start": 3, "end": 1}],
        })
        self.assertTrue(any("時間區間無效" in e for e in errs2))
        self.assertTrue(any("speed" in e for e in errs2))
        self.assertTrue(any("titles[0]" in e for e in errs2))

        # Valid minimal schema (without disk check)
        errs3 = validate_edit_schema({
            "type": "S",
            "clips": [{"src": "raw/a.mp4", "in": 0, "out": 3.5}],
            "titles": [{"start": 0.5, "end": 2.5, "style": "reels_italic", "text": "測試"}],
        })
        self.assertEqual(errs3, [])

    def test_reference_usage_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "references"
            (ref / "editing").mkdir(parents=True)
            (ref / "_private").mkdir()
            for d in ("editing", "_private"):
                (ref / d / "a.md").write_text("音樂不要先出，先讓現場聲\n帶觀眾進場。", encoding="utf-8")
            good = {"note": "editing/a.md", "quote": "先讓現場聲帶觀眾進場", "skill": "聲音先行", "why": "開場有海浪", "at": 1.5}
            skipped = {**{k: v for k, v in good.items() if k != "at"}, "skipped": "開場沒有現場聲"}
            bad = {
                "找不到筆記": {"note": "editing/b.md"}, "quote": {"quote": "筆記裡沒有的一句話"},
                "why": {"why": ""}, "片長": {"at": [1, 99]}, "還沒標": {"at": []},
            }
            with mock.patch.object(qa, "ROOT", Path(tmp)):
                self.assertEqual([r[-1] for r in qa.ref_rows({"refs": [good, skipped]}, 10)], ["", ""])
                for word, change in bad.items():
                    self.assertIn(word, qa.ref_rows({"refs": [{**good, **change}]}, 10)[0][-1])
                for note in ("_private/a.md", "../outside.md"):
                    self.assertIn("找不到筆記", qa.ref_rows({"refs": [{**good, "note": note}]}, 10)[0][-1])
        self.assertTrue(qa._l12({}, []))

    def test_smart_cmap_mapping_and_reels_italic_render(self):
        self.assertIn("reels_italic", TITLE_STYLES)
        tt_font = ATELIER_ROOT / "library" / "fonts" / "TTZhiHeiF-W4.ttf"
        if tt_font.is_file():
            mapped = map_text_for_font(str(tt_font), "應徵的職位")
            # 徵 exists in cmap so it stays 徵; 應 and 職 map to 应 and 职
            self.assertEqual(mapped, "应徵的职位")
            mapped2 = map_text_for_font(str(tt_font), "是我的隨身行充")
            self.assertEqual(mapped2, "是我的随身行充")

            with tempfile.TemporaryDirectory() as td:
                out_png = Path(td) / "reels_title.png"
                make_title(
                    {"style": "reels_italic", "kicker": "應徵的職位", "text": "是我的隨身行充"},
                    1080, 1920, out_png,
                )
                self.assertTrue(out_png.is_file() and out_png.stat().st_size > 10_000)

    def test_clean_project_preserves_sources_and_outputs(self):
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "261221-S01-Test"
            (proj / "raw").mkdir(parents=True)
            (proj / "out").mkdir(parents=True)
            (proj / "work" / "_tmp_cache").mkdir(parents=True)
            (proj / "work" / "contact").mkdir(parents=True)

            (proj / "raw" / "clip.mp4").write_bytes(b"raw")
            (proj / "out" / "final_S.mp4").write_bytes(b"final")
            (proj / "work" / "edit.json").write_text("{}", encoding="utf-8")
            (proj / "work" / "render.mp4").write_bytes(b"0" * 4096)
            (proj / "work" / "_tmp_cache" / "x.png").write_bytes(b"1" * 2048)

            # Dry run deletes nothing
            targets, sz = clean_project(proj, dry_run=True)
            self.assertEqual(len(targets), 2)
            self.assertEqual(sz, 6144)
            self.assertTrue((proj / "work" / "render.mp4").exists())

            # Real clean removes only intermediates
            clean_project(proj, dry_run=False)
            self.assertFalse((proj / "work" / "render.mp4").exists())
            self.assertFalse((proj / "work" / "_tmp_cache").exists())
            self.assertTrue((proj / "raw" / "clip.mp4").exists())
            self.assertTrue((proj / "out" / "final_S.mp4").exists())
            self.assertTrue((proj / "work" / "edit.json").exists())
            self.assertTrue((proj / "work" / "contact").exists())

    def test_beats_detection_smoke(self):
        # Run on any existing audio file in library/music or library/sfx if present
        candidates = list((ATELIER_ROOT / "library").rglob("*.mp3")) + list((ATELIER_ROOT / "library").rglob("*.wav"))
        if candidates:
            res = detect_beats(candidates[0])
            self.assertIn("bpm", res)
            self.assertIn("accents", res)
            self.assertGreater(res["duration_s"], 0)

    def test_spatial_eq_and_procedural_sfx(self):
        f = spatial_eq_filter({"hp": 80, "lp": 2400, "pan": -0.5, "reverb": True})
        self.assertIn("highpass=f=80", f)
        self.assertIn("lowpass=f=2400", f)
        self.assertIn("aecho=", f)
        self.assertIn("pan=stereo|c0=1.000*c0|c1=0.500*c1", f)

        c = cue_chain({"in": 0, "out": 5, "at": 2, "lp": 2000, "pan": 0.4}, "[a1]", "[1:a]")
        self.assertIn("lowpass=f=2000", c)
        self.assertIn("pan=stereo|c0=0.600*c0|c1=1.000*c1", c)

        with tempfile.TemporaryDirectory() as td:
            out = generate_sfx("wind_snow", out_path=Path(td) / "wind.wav", dur=1.5)
            self.assertTrue(out.is_file() and out.stat().st_size > 100_000)
            out2 = generate_sfx("whoosh_soft", out_path=Path(td) / "whoosh.wav", dur=1.0)
            self.assertTrue(out2.is_file() and out2.stat().st_size > 50_000)
            self.assertGreaterEqual(len(SFX_PRESETS), 10)

    def test_ambience_segments_schema_and_fcpxml(self):
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "p"
            (proj / "work").mkdir(parents=True)
            generate_sfx("room_tone", out_path=proj / "a.wav", dur=4)
            seg = lambda total=60, **ab: ambience_segments({"src": "a.wav", **ab}, proj, total)

            # 沒給 dur / out 也有淡入淡出，且不超過影片結尾
            self.assertEqual([(s["in"], s["out"], s["fi"], s["fo"]) for s in seg()], [(0.0, 4.0, 1.5, 1.8)])
            self.assertEqual(seg(total=3, at=1)[0]["out"], 2.0)
            self.assertEqual(seg(total=3, at=5), [])

            # 循環：涵蓋整段 dur、相鄰兩段交疊且淡化等長、不讀超過素材
            for src_dur in (0.6, 2, 4):
                generate_sfx("room_tone", out_path=proj / "a.wav", dur=src_dur)
                for dur in (src_dur + 0.1, 7.3, 13, 20):
                    for start in (0, src_dur * 0.95):
                        ss = seg(at=2, dur=dur, **{"in": start})
                        ends = [s["at"] + s["out"] - s["in"] for s in ss]
                        self.assertGreater(len(ss), 1)
                        self.assertAlmostEqual(ends[-1], 2 + dur, places=2)
                        for s, n, end in zip(ss, ss[1:], ends):
                            self.assertAlmostEqual(end - n["at"], s["fo"], places=2)
                            self.assertAlmostEqual(s["fo"], n["fi"], places=2)
                        for s in ss:
                            self.assertLessEqual(s["out"], src_dur + 0.001)
                            self.assertLessEqual(s["fi"] + s["fo"], s["out"] - s["in"] + 0.002)

            edit = proj / "work" / "edit.json"
            e = {"type": "S", "clips": [{"src": "a.wav", "in": 0, "out": 12}], "ambience": [{"src": "a.wav", "dur": 10}]}
            self.assertEqual(validate_edit_schema(e, proj), [])
            for bad in ({}, {"src": "none.wav"}, {"src": "a.wav", "dur": 0}, {"src": "a.wav", "at": -1},
                        {"src": "a.wav", "in": 99}, {"src": "a.wav", "dur": "5"}):
                errs = validate_edit_schema({**e, "ambience": [bad]}, proj)
                self.assertTrue(errs and "ambience[0]" in errs[0], bad)

            edit.write_text(json.dumps(e), encoding="utf-8")
            cmd_fcpxml(SimpleNamespace(edit=edit, out=None))
            beds = ET.parse(proj / "work" / "p.fcpxml").findall(".//asset-clip[@role='effects']")
            self.assertGreater(len(beds), 1)
            self.assertEqual({b.get("lane") for b in beds}, {"-2", "-3"})
            self.assertEqual(beds[0].find("adjust-volume").get("amount"), "-18dB")

            # 結構錯誤要在接片前就停下來
            edit.write_text(json.dumps({**e, "ambience": [{"src": "none.wav"}]}), encoding="utf-8")
            with self.assertRaises(SystemExit):
                cmd_render(SimpleNamespace(edit=edit))
            self.assertFalse((proj / "work" / "render.mp4").exists())


    def test_private_folder_is_not_indexed(self):
        import engine.build_knowledge as kb
        import measure_media as mm
        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "references"
            for name in ("editing", mm.PRIVATE):
                (ref / name / "sub").mkdir(parents=True)
                (ref / name / "sub" / "a.mp4").write_bytes(b"x")
            with mock.patch.object(kb, "REF", ref), mock.patch.object(kb, "K", Path(tmp) / "kb"):
                self.assertEqual(list(kb.index_files()), ["editing/sub/a.mp4"])
            with mock.patch.object(mm, "measure", return_value={"samples": []}):
                mm.scan(ref, Path(tmp) / "k" / "media.json", False)
            self.assertEqual(list(mm.read(Path(tmp) / "k" / "media.json")), ["editing/sub/a.mp4"])

    def test_detect_cuts_merges_flash(self):
        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / "flash.mp4"
            # 1.0s 閃白兩格（進、出算同一刀），2.0s 真正換畫面
            subprocess.run(
                ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=black:s=160x90:r=30:d=3", "-vf",
                 "drawbox=color=white:t=fill:enable='between(n,30,31)+gte(n,60)'", str(clip)],
                check=True,
            )
            self.assertEqual([round(t, 1) for t in detect_cuts(clip)], [1.0, 2.0])

    def test_cards_have_no_dark_band_and_stay_centred(self):
        import numpy as np
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            for style in ("hero", "chapter", "line", "vertical_spine", "reels_italic"):
                for text in ("上海的夜晚", "那年我們都在路上慢慢走回家"):
                    out = Path(td) / "t.png"
                    make_title({"style": style, "text": text, "sub": "SUMMER 2026", "kicker": "第二章"}, 1080, 1920, out)
                    a = np.array(Image.open(out))
                    alpha = a[..., 3]
                    self.assertEqual(alpha[:, [0, -1]].max(), 0, f"{style}：碰到畫面左右邊緣")
                    dark = (alpha > 0) & (a[..., :3].max(-1) < 60)
                    self.assertLessEqual(alpha[dark].max(), 130, f"{style}：陰影太重")
                    if style != "vertical_spine":
                        xs = np.where((a[..., 0] > 200) & (alpha > 128))[1]
                        self.assertAlmostEqual((xs.min() + xs.max()) / 2, 540, delta=20, msg=style)

    def test_workdir_finds_project_from_raw_subfolder(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "p").mkdir()
            want = (Path(td) / "p" / "work").resolve()
            for sub in ("raw", "raw/05_五月/a"):
                self.assertEqual(workdir(Path(td) / "p" / sub / "a.mov"), want)

    def test_scan_look_flags_dim_cards_and_green_shots(self):
        with tempfile.TemporaryDirectory() as td:
            out, png = Path(td) / "a.mp4", Path(td) / "t.png"
            make_title({"text": "測試"}, 1080, 1920, png)
            graph = (
                "color=0xE8E8E8:s=1080x1920:d=1[a];color=0x303030:s=1080x1920:d=1[b];color=0x788878:s=1080x1920:d=2[c];"
                "[a][b][c]concat=n=3[v];[v][0:v]overlay=enable='lt(t,2)'"
            )
            subprocess.run(["ffmpeg", "-v", "error", "-i", str(png), "-filter_complex", graph, "-pix_fmt", "yuv420p", str(out)], check=True)
            titles = [{"text": "測試", "start": i, "end": i + 1} for i in range(3)]  # 第三張不在畫面上
            titles.append({"text": "測試", "style": "note", "start": 3, "end": 4})
            tl = [({}, i, 1, [Path(f"{i}.mov")]) for i in range(4)]
            dim, green, unchecked = qa.scan_look(out, {"type": "S", "titles": titles}, tl)
        self.assertEqual([int(t) for t, _ in dim], [0])
        self.assertEqual([t for t, _ in green], [2, 3])
        self.assertEqual(unchecked, 2)

    def test_scan_catches_bad_frames_and_dropouts(self):
        import numpy as np
        rng = np.random.default_rng(0)
        scene = lambda v: np.full((64, 36), v, np.int16) + rng.integers(-20, 20, (64, 36))
        a, b = scene(120), scene(60)
        clean = np.array([a] * 40 + [b] * 40).astype(np.uint8)
        fade = np.array([a * k // 40 for k in range(40, 0, -1)]).clip(0, 255).astype(np.uint8)
        self.assertEqual(qa.scan_frames(clean, 30), [])
        self.assertEqual(qa.scan_frames(fade, 30), [])
        for at, n in ((10, 1), (39, 2)):
            bad = clean.copy()
            bad[at:at + n] = 0
            self.assertEqual([(round(t * 30), m) for t, m in qa.scan_frames(bad, 30)], [(at, f"閃過 {n} 格黑畫面")])
        flick = clean.copy()
        flick[10:34:2] += 8
        self.assertEqual([m[:6] for _, m in qa.scan_frames(flick, 30)], ["畫面連續閃爍"])

        y = rng.normal(0, 0.05, 16000 * 6).astype(np.float32)
        self.assertEqual(qa.scan_audio(y, 16000), [])
        cut = y.copy()
        cut[32000:35200] = 0
        self.assertEqual(qa.scan_audio(cut, 16000), [(2.0, "聲音斷掉 0.20 秒")])
        self.assertEqual(qa.scan_audio(cut, 16000, [(1.8, 2.4)]), [])
        jump = y.copy()
        jump[48000:] *= 0.05
        self.assertEqual([m[:5] for _, m in qa.scan_audio(jump, 16000)], ["音量突然變"])

    def test_loudness_silent_and_quiet_opening(self):
        with tempfile.TemporaryDirectory() as td:
            make = lambda name, src: subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=black:s=64x64:r=30:d=8", "-f", "lavfi", "-i", src,
                 "-t", "8", "-c:v", "libx264", "-c:a", "aac", "-b:a", "192k", str(Path(td) / name)], check=True)
            make("silent.mp4", "anullsrc=r=48000:cl=stereo")
            normalize_loudness(Path(td) / "silent.mp4")
            self.assertEqual(loudness(Path(td) / "silent.mp4")[1], float("-inf"))

            # 前 4 秒很小聲、後面有尖峰：補正後開頭只能跟著整支一起變大
            make("q.mp4", "aevalsrc='if(lt(t,4),0.01,0.05)*sin(880*t)+if(gt(t,4),0.7*sin(1200*t)*lt(mod(t,1),0.01))':s=48000:c=stereo")
            f = Path(td) / "q.mp4"
            level = lambda ss: float(subprocess.run(
                ["ffmpeg", "-hide_banner", "-ss", str(ss), "-t", "2", "-i", str(f), "-af", "volumedetect", "-f", "null", "-"],
                capture_output=True, text=True).stderr.split("mean_volume: ")[1].split(" dB")[0])
            before = (loudness(f)[0], level(1))
            normalize_loudness(f)
            lufs, peak = loudness(f)
            self.assertLessEqual(peak, -1.0)
            self.assertGreater(lufs, before[0])
            self.assertLessEqual(level(1) - before[1], -15 - before[0] + 0.5)

    def test_gate_blocks_bad_exports(self):
        with tempfile.TemporaryDirectory() as td:
            work, out = Path(td) / "p" / "work", Path(td) / "p" / "out"
            work.mkdir(parents=True)
            tone = ["-f", "lavfi", "-i", "sine=440:r=48000:d=3"]
            pic = lambda size: ["-f", "lavfi", "-i", f"testsrc2=s={size}:r=30:d=3"]
            make = lambda f, *args: subprocess.run(["ffmpeg", "-y", "-v", "error", *args, str(f)], check=True)
            make(work / "rough.mp4", *pic("270x480"), *tone, "-shortest")
            args = ["export", str(work / "rough.mp4"), "S"]

            main(args)
            good = out / "final_S.mp4"
            self.assertTrue(all(ok for _, ok, _ in qa.gate_rows(good, "S")), qa.gate_rows(good, "S"))
            self.assertEqual(list(work.glob("未過關_*")), [])
            main(["gate", str(good), "S"])
            failed = lambda f, kind="S": {n for n, ok, _ in qa.gate_rows(f, kind) if not ok}
            self.assertEqual(failed(good, "L"), {"畫面"})

            before = good.read_bytes()
            with mock.patch("atelier.render.normalize_loudness"), self.assertRaises(SystemExit):
                main(args)
            self.assertEqual(good.read_bytes(), before)
            held = work / "未過關_final_S.mp4"
            self.assertEqual(failed(held), {"音量"})
            with self.assertRaises(SystemExit):
                main(["gate", str(held), "S"])

            bad = work / "bad.mp4"
            make(bad, "-i", str(good), "-c", "copy", "-movflags", "0")
            self.assertEqual(failed(bad), {"聲音與播放"})
            make(bad, "-i", str(good), "-c", "copy", "-an", "-movflags", "+faststart")
            self.assertEqual(failed(bad), {"聲音與播放"})
            make(bad, "-i", str(good), "-vf", "setparams=color_trc=smpte2084", "-c:a", "copy", "-movflags", "+faststart")
            self.assertEqual(failed(bad), {"色彩"})
            make(bad, "-i", str(good), "-c:v", "copy", "-af", "volume=20dB", "-c:a", "aac", "-movflags", "+faststart")
            self.assertEqual(failed(bad), {"音量", "峰值"})
            make(bad, "-i", str(good), "-vf", "noise=alls=90:allf=t", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "10",
                 "-t", "1", "-c:a", "copy", "-movflags", "+faststart")
            self.assertIn("位元率", failed(bad))

    def test_hollow_title_opens_without_a_fade(self):
        import numpy as np
        with tempfile.TemporaryDirectory() as td:
            mov = Path(td) / "h.mov"
            make_hollow_title({"props": {"text": "大海"}, "start": 0, "end": 3}, 270, 480, 30, mov)
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(mov), "-vf", "alphaextract,format=gray",
                                  "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
        a = np.frombuffer(raw, np.uint8).reshape(-1, 480, 270)
        self.assertEqual(a[0].min(), 255)
        self.assertLess(a[30].min(), 5)
        self.assertGreater(a[70].max(), 250)
        self.assertLess(a[-1].mean(), 40)

    def test_wipe_in_keeps_timeline(self):
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "p"
            (proj / "raw").mkdir(parents=True)
            (proj / "work").mkdir()
            for name, col in (("a", "red"), ("b", "blue")):
                subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color={col}:s=108x192:r=30:d=2",
                                str(proj / "raw" / f"{name}.mp4")], check=True)
            e = {"type": "S", "clips": [{"src": "raw/a.mp4", "in": 0, "out": 2}, {"src": "raw/b.mp4", "in": 0, "out": 2, "wipe_in": 0.6}]}
            edit = proj / "work" / "edit.json"
            edit.write_text(json.dumps(e), encoding="utf-8")
            self.assertEqual(validate_edit_schema(e, proj), [])
            self.assertTrue(validate_edit_schema({**e, "clips": e["clips"][::-1]}, proj))
            with mock.patch("atelier.render.export_edit"):
                cmd_render(SimpleNamespace(edit=edit))
            out = proj / "work" / "render.mp4"
            self.assertAlmostEqual(duration(out), 4.0, delta=0.05)
            px = lambda t: subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(out), "-frames:v", "1", "-vf",
                                           "scale=2:2:flags=area", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
            self.assertGreater(px(1.9)[0], 200)
            mid = px(2.3)
            self.assertGreater(abs(mid[0] - mid[9]), 60)  # 左上和右下還是不同鏡頭：正在斜掃
            self.assertLess(px(2.8)[0], 40)


if __name__ == "__main__":
    unittest.main()
