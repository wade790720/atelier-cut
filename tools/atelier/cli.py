"""Atelier Cut CLI entrypoint and built-in self-test."""
import argparse
import sys
from pathlib import Path

from .audio import cmd_beats, cmd_cut, cmd_stems, cmd_transcribe, cue_chain, keep_segments, loudness_gain, music_chain, srt_time
from .common import ROOT
from .components import COMPONENTS, cmd_components, expand
from .nle import cmd_fcpxml, cmd_jianying, cover_scale
from .qa import LINT_RULES, cmd_contact, cmd_gate, cmd_lint, cmd_recipes, cmd_retro, cmd_review
from .render import cmd_export, cmd_render, focus_place, match_filter
from .sfx_gen import cmd_sfx
from .workspace import cmd_analyze, cmd_catalog, cmd_clean, cmd_grab, cmd_ingest, cmd_learn, cmd_new, cmd_understand

CLI_DOC = """Atelier Cut 剪輯工具。用法：python tools/studio.py <指令> -h

new        建立專案 projects/YYMMDD-S01-主題（S=短影音 / L=長影音）
ingest     毛片攝入：偵測 HEVC/HDR 自動轉 SDR BT.709（原檔備份不刪），可選依月份歸檔
understand 通用素材理解：掃描專案 raw/ 產出 Shot Cards（動作高光、音訊、調色、可選 VLM/CLIP）
grab       用 yt-dlp 下載參考影片到 references/<music|editing|storytelling|characters>/
learn      拆解參考片（小紅書/YouTube/本地）：抽縮圖表、節奏、色彩與音量 → 生成拆解筆記模板
transcribe faster-whisper 轉錄 → 繁體 .srt + .json（含逐字時間）+ .txt
cut        偵測靜音、剪掉氣口 → rough_cut.mp4 + _cuts.json
analyze    鏡頭切換統計（平均鏡長、每分鐘剪接數）
render     依 work/edit.json 剪輯清單接片 → out/final.mp4（前後自動跑 lint、review）
lint       依 references/剪輯守則.md 檢查 edit.json，render 前自動跑
recipes    情緒配方檢查：哪些已成立、可以加、缺什麼，並列出參考片出處（只讀）
contact    素材縮圖表：每支影片依間隔抽格並標秒數，挑入點用 → work/contact/
gate       上傳成片必過規格（色彩、畫面、位元率、響度、聲音與播放），沒過就報錯；render／export 自動跑
review     成片自我驗收：縮圖總覽、音量、節奏、BT.709 檢查 → work/review.md
retro      專案復盤（提案確認制）：產生 work/復盤.md，含客觀評分與待確認升級提案
fcpxml     依 work/edit.json 匯出 FCPXML 1.9 時間軸 → 1 鍵匯入 DaVinci Resolve 精雕
jianying   依 work/edit.json 產生剪映草稿，在剪映裡逐段編輯
export     依 S/L 規格輸出成片，可燒字幕、疊配樂、微動態字卡與 J-Cut 空間聲場
catalog    重建 library/catalog.json 素材索引
components 列出剪輯元件並重建元件庫預覽頁 references/components/index.html
stems      Demucs 分離音軌（人聲 / 鼓 / 貝斯 / 其他）→ <歌名>_stems/
beats      偵測配樂 BPM 與強拍／章節重音落點（卡點參考）
sfx        程式合成氛圍環境音與過場音效（list / init / gen / ai）
clean      清理專案 work/ 可重建中繼檔（保留 raw/、out/、edit.json）

輸入檔在專案的 raw/ 裡時，產出自動寫到同專案的 work/（raw/ 唯讀）。
"""

COMMANDS = {
    "new": cmd_new,
    "ingest": cmd_ingest,
    "understand": cmd_understand,
    "grab": cmd_grab,
    "learn": cmd_learn,
    "transcribe": cmd_transcribe,
    "cut": cmd_cut,
    "analyze": cmd_analyze,
    "export": cmd_export,
    "render": cmd_render,
    "fcpxml": cmd_fcpxml,
    "jianying": cmd_jianying,
    "lint": cmd_lint,
    "recipes": cmd_recipes,
    "contact": cmd_contact,
    "gate": cmd_gate,
    "review": cmd_review,
    "retro": cmd_retro,
    "catalog": cmd_catalog,
    "components": cmd_components,
    "stems": cmd_stems,
    "beats": cmd_beats,
    "sfx": cmd_sfx,
    "clean": cmd_clean,
}


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=CLI_DOC, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("new")
    s.add_argument("type", choices="SL")
    s.add_argument("topic")

    s = sub.add_parser("ingest", help="毛片攝入：HDR/HEVC 轉 BT.709 SDR（原檔備份），可選依月份歸檔")
    s.add_argument("folder", help="要整理的毛片資料夾（如 inbox/ 或 projects/xxx/raw）")
    s.add_argument("--transcode-hevc", action="store_true", help="非 HDR 的 HEVC 也轉成 H.264 方便預覽")
    s.add_argument("--by-month", action="store_true", help="依檔案日期自動分進 YYYY-MM 資料夾")

    s = sub.add_parser("understand", help="通用素材理解：產出結構化 Shot Cards（work/perception/shots.json + shots.md）")
    s.add_argument("target", help="專案資料夾（如 projects/261218-S01-2026Recap）或任意素材資料夾")
    s.add_argument("--vision", action="store_true", help="啟用本機 Ollama VLM 語意標註（場景/動作/視線/情緒/個資風險）")
    s.add_argument("--model", default="qwen3.5:9b", help="Ollama VLM 模型名稱（預設 qwen3.5:9b）")
    s.add_argument("--clip", action="store_true", help="啟用本機 CLIP ONNX 產生視覺向量（供首尾呼應與 Match Cut 搜尋）")
    s.add_argument("--limit", type=int, help="僅分析前 N 個素材（快速測試用）")
    s.add_argument("--force", action="store_true", help="忽略快取，全部重新分析")

    s = sub.add_parser("grab")
    s.add_argument("url")
    s.add_argument("category", choices=["music", "editing", "storytelling", "characters"])

    s = sub.add_parser("learn", help="拆解參考片（小紅書/YouTube/本地）：抽縮圖表、切點節奏與拆解筆記模板")
    s.add_argument("input", help="參考影片檔路徑")

    s = sub.add_parser("transcribe")
    s.add_argument("input")
    s.add_argument("--out")
    s.add_argument("--model", default="large-v3")
    s.add_argument("--lang", default="zh")
    s.add_argument("--max-chars", type=int, default=16, help="每行字幕字數上限（短影音建議 12）")

    s = sub.add_parser("cut")
    s.add_argument("input")
    s.add_argument("--out")
    s.add_argument("--db", type=float, default=-35, help="低於此音量算靜音")
    s.add_argument("--min-silence", type=float, default=0.4, help="靜音超過幾秒才剪")
    s.add_argument("--pad", type=float, default=0.12, help="每段前後保留秒數")
    s.add_argument("--dry-run", action="store_true", help="只算剪點不輸出")

    s = sub.add_parser("analyze")
    s.add_argument("input")
    s.add_argument("--threshold", type=float, default=0.2)

    s = sub.add_parser("export")
    s.add_argument("input")
    s.add_argument("type", choices="SL")
    s.add_argument("--srt")
    s.add_argument("--music")
    s.add_argument("--music-db", type=float, default=-16)
    s.add_argument("--music-start", type=float, default=0, help="配樂第幾秒才進場（先讓旁白和現場聲出來）")
    s.add_argument("--music-tail", type=float, default=0, help="片尾留幾秒混響＋回聲尾巴，取代直接截斷，建議 3")
    s.add_argument("--font", default="Microsoft JhengHei")
    s.add_argument("--out")
    s.add_argument("--lut", help="FlexPresets 名稱（重磅電影 / 重磅電影3）或 .cube 路徑")
    s.add_argument("--lut-strength", type=float, default=0.7, help="0–1，跟剪映濾鏡強度一樣，建議 0.5–0.8")

    s = sub.add_parser("render")
    s.add_argument("edit", help="專案的 work/edit.json")
    s.add_argument("--export-only", action="store_true", help="沿用 work/render.mp4，只重跑配樂、字卡、調色")

    s = sub.add_parser("fcpxml", help="匯出 FCPXML 1.9 時間軸，1 鍵匯入 DaVinci Resolve 精雕")
    s.add_argument("edit", help="專案的 work/edit.json")
    s.add_argument("--out", help="輸出 .fcpxml 路徑")

    s = sub.add_parser("jianying")
    s.add_argument("edit", help="專案的 work/edit.json")
    s.add_argument("--drafts", help="剪映草稿資料夾，預設從剪映設定讀取")

    s = sub.add_parser("lint")
    s.add_argument("edit", help="專案的 work/edit.json")

    s = sub.add_parser("recipes", help="情緒配方檢查（只讀，不改 edit.json）")
    s.add_argument("edit", help="專案的 work/edit.json")

    s = sub.add_parser("contact")
    s.add_argument("inputs", nargs="+")
    s.add_argument("--step", type=float, help="每幾秒抽一格，預設全長的 1/20")
    s.add_argument("--out", help="輸出資料夾，預設同專案 work/contact/")

    s = sub.add_parser("gate", help="檢查任何成片（含 DaVinci 輸出）是否符合上傳規格，沒過回傳錯誤")
    s.add_argument("video", help="要檢查的成片")
    s.add_argument("type", choices="SL")

    s = sub.add_parser("review")
    s.add_argument("edit", help="專案的 work/edit.json")
    s.add_argument("--video", help="要驗收的影片，預設 out/final_S|L.mp4")

    s = sub.add_parser("retro")
    s.add_argument("edit", help="專案的 work/edit.json")

    sub.add_parser("catalog")
    sub.add_parser("components", help="列出剪輯元件：名稱、守則、用在哪、參數")

    s = sub.add_parser("stems")
    s.add_argument("input")
    s.add_argument("--out", help="輸出資料夾，預設同專案 work/")
    s.add_argument("--model", default="htdemucs", help="htdemucs = 4 軌；htdemucs_6s = 6 軌（多吉他、鋼琴）")
    s.add_argument("--two", choices=["vocals", "drums", "bass"], help="只分兩軌，例如 --two vocals → 人聲 + 去人聲伴奏")

    s = sub.add_parser("beats", help="偵測配樂 BPM 與強拍／重音落點，供章節轉場卡點參考")
    s.add_argument("input", help="音檔或影片路徑")
    s.add_argument("--min-gap", type=float, default=0.45, help="相鄰拍點最小間隔秒數（預設 0.45）")
    s.add_argument("--accents", type=int, default=12, help="輸出前 N 個主要重音落點（預設 12）")
    s.add_argument("--out", help="選填：將完整節拍 JSON 存檔")

    s = sub.add_parser("sfx", help="程式合成或本機 AI 生成氛圍環境音與寫實 Foley 音效（48kHz 立體聲 WAV）")
    s.add_argument("action", choices=["list", "init", "gen", "ai"], help="list=列出預設 / init=生成基礎包 / gen=合成預設 / ai=AudioLDM2 文字生寫實音效")
    s.add_argument("name", nargs="?", help="gen 時指定預設名，ai 時輸入英文音效描述 prompt")
    s.add_argument("--dur", type=float, help="自訂秒數")
    s.add_argument("--out", help="選填：自訂輸出 .wav 路徑")

    s = sub.add_parser("clean", help="清理專案 work/ 可重建中繼檔（保留 raw/、out/、edit.json）")
    s.add_argument("project", help="專案資料夾路徑（如 projects/261218-S01-2026Recap）")
    s.add_argument("--dry-run", action="store_true", help="僅預覽要刪除的項目與空間，不實際刪除")

    a = p.parse_args(argv)
    COMMANDS[a.cmd](a)


def selftest():
    assert keep_segments([(1, 2), (5, 5.5)], 10, 0.1) == [(0, 1.1), (1.9, 5.1), (5.4, 10)]
    assert keep_segments([(0, 3)], 4, 0.1) == [(2.9, 4)]
    assert srt_time(3661.5) == "01:01:01,500"
    assert music_chain(-16, 0, 0, 30) == "[1:a]volume=-16dB[m]"
    assert "adelay=5000:all=1" in music_chain(-16, 5, 3, 30) and "[mt]atrim=26.000:27.000" in music_chain(-16, 5, 3, 30)
    assert music_chain(-5, 0, 0, 30, "[mx1]") == "[mx1]volume=-5dB[m]"
    neutral = {"YAVG": 100, "SATAVG": 30, "UAVG": 128, "VAVG": 128}
    assert match_filter(neutral, neutral) == "eq=gamma=1.000:saturation=1.000,lutyuv=u='val-(0.0)':v='val-(0.0)'"
    assert focus_place(1080, 1920, 1080, 1920, 0.5, 0.5) == (1080, 1920, 0, 0)
    assert focus_place(3000, 4000, 1080, 1920, 0.4, 0.5) == (1440, 1920, -36, 0)
    assert focus_place(3000, 4000, 1080, 1920, 0.5, 0.9) == (1440, 1920, -180, 0)
    assert cover_scale(1080, 1920, 1080, 1920) == 1
    assert abs(cover_scale(3000, 2000, 1080, 1920) - 2.6667) < 1e-3
    assert abs(cover_scale(3000, 4000, 1080, 1920) - 1.7778 / 1.3333) < 1e-3
    assert "gamma=1.350" in match_filter({**neutral, "YAVG": 10}, neutral)
    e0 = {"type": "S", "music": "x", "music_start": 0, "clips": []}
    tl0 = [({"src": "a"}, 0, 9.0, [Path("a.mov")])] * 2
    ids = lambda e, tl: [rid for rid, _, fn in LINT_RULES if rid not in ("L04", "L08", "L09", "L11", "L12") and fn(e, tl)]
    assert ids(e0, tl0) == ["L01", "L02", "L06", "L07"]
    assert ids({**e0, "music_start": 1.5, "music_tail": 3, "titles": [{"start": 1}]}, [(*tl0[0][:2], 4.0, tl0[0][3])] * 2) == []
    assert next(fn for rid, _, fn in LINT_RULES if rid == "L11")({}, tl0) == ["a.mov：沒看過縮圖表，先跑 contact 再選入點"]
    cue = cue_chain({"in": 10, "out": 40, "at": 46.1, "db": -4}, "[mc0]", "[3:a]")
    assert cue.startswith("[3:a]atrim=10:40,") and "afade=t=out:st=28.000:d=2" in cue and cue.endswith("adelay=46100:all=1[mc0]")
    assert loudness_gain(-17.3, -3.4) == 2.3 and loudness_gain(-15.2, -1) == 0.0
    assert loudness_gain(-20, -2) == 1.0
    x = expand({
        "type": "S", "titles": [{"start": 0.5, "end": 2}],
        "clips": [
            {"src": "a.mov", "in": 0, "out": 4, "use": {"sound_first": {}, "chapter": {"text": "出發"}}},
            {"src": "b.mov", "in": 10, "out": 13, "use": {"brake": {}, "flash_beat": {}}},
            {"use": {"quick_cuts": {"srcs": ["c.jpg", ["d.mov", 2]], "each": 0.5}}},
        ],
    })
    assert [c.get("src") for c in x["clips"]] == ["a.mov", "b.mov", "c.jpg", "d.mov"]
    assert x["clips"][0]["vfade_in"] == 1.5 and x["clips"][0]["fade_in"] == 0.5 and "use" not in x["clips"][0]
    assert x["clips"][3] == {"src": "d.mov", "in": 2, "out": 2.5, "mute": True, "flash": 0.15}
    assert [t["start"] for t in x["titles"]] == [0.3, 0.5]
    assert x["ducks"] == [{"start": 2.8, "end": 4.0, "db": -30}]
    assert [s["at"] for s in x["sfx"]] == [4.0, 7.5]
    y = expand({"type": "S", "clips": [{"src": "a", "in": 0, "out": 2}, {"src": "b", "in": 0, "out": 4, "use": {"intro_card": {"name": "阿凱"}}}]})
    assert y["overlays"] == [{"comp": "IntroCard", "props": {"name": "阿凱"}, "start": 2.3, "end": 5.3}]
    h = expand({"type": "S", "clips": [{"src": "a", "in": 0, "out": 4, "use": {"hollow_title": {"text": "大海"}}}]})
    assert h["overlays"] == [{"comp": "HollowTitle", "props": {"text": "大海"}, "start": 0, "end": 3}]
    j = expand({"type": "S", "clips": [{"src": "a.jpg", "in": 0, "out": 3},
                                       {"src": "b.mov", "in": 5, "out": 9, "use": {"jcut": {"lead": 1.6}}},
                                       {"src": "c.mov", "in": 0.5, "out": 4, "use": {"jcut": {}}}]})["sfx"]
    assert [(s["at"], s["in"], s["out"]) for s in j] == [(1.4, 3.4, 9), (6.5, 0.0, 4)]  # c 的入點被 0 擋住，lead 縮成 0.5
    assert j[0]["reverb"] and j[0]["fi"] == 1.6 and j[1]["fi"] == 0.5
    assert expand({"type": "S", "clips": [{"src": "a.jpg", "in": 0, "out": 3, "use": {"jcut": {"src": "w.mov", "out": 4}}}]})["sfx"][0]["at"] == -1.2
    assert "aecho=0.88" in cue_chain({"in": 0, "out": 9, "at": 0, "reverb": True}, "[m0]", "[1:a]")
    assert "aecho" not in cue_chain({"in": 0, "out": 9, "at": 0}, "[m0]", "[1:a]")
    assert expand({"type": "S", "clips": [{"src": "a", "in": 0, "out": 1}]}) == {"type": "S", "clips": [{"src": "a", "in": 0, "out": 1}]}
    missing = [k for k in COMPONENTS if not (ROOT / "references" / "components" / k / "work" / "edit.json").exists()]
    assert not missing, f"元件缺範例 edit.json，知識庫會無法重建：{missing}"
    print("selftest ok")
