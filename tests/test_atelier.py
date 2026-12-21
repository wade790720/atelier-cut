"""Automated regression test suite for Atelier Cut core modules."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from atelier.audio import detect_beats, keep_segments, loudness_gain, srt_time
from atelier.cli import selftest
from atelier.common import ROOT as ATELIER_ROOT, map_text_for_font
from atelier.qa import validate_edit_schema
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


if __name__ == "__main__":
    unittest.main()
