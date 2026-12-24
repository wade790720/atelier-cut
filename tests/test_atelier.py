"""Automated regression test suite for Atelier Cut core modules."""
import json
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from atelier.audio import ambience_segments, cue_chain, detect_beats, keep_segments, loudness_gain, spatial_eq_filter, srt_time
from atelier.cli import selftest
from atelier.common import ROOT as ATELIER_ROOT, map_text_for_font
from atelier.nle import cmd_fcpxml
from atelier.qa import validate_edit_schema
from atelier.render import cmd_render
from atelier.sfx_gen import SFX_PRESETS, generate_sfx
from atelier.titles import TITLE_STYLES, make_title
from atelier.workspace import clean_project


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


if __name__ == "__main__":
    unittest.main()
