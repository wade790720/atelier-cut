# Atelier Cut

AI 驅動的自我進化剪片工作室（支援長影音 16:9 與短影音 9:16）。採用開源友善架構：核心引擎、剪輯守則、參考拆解筆記與專案範本進 Git 追蹤；原始毛片、共用素材庫、本地模型與個人品味檔透過 `.gitignore` 留在本地。

在專案根目錄開啟 AI 助手時，會自動讀取 [CLAUDE.md](CLAUDE.md) 內的規則與工作流。

## 目錄結構

```text
atelier-cut/
├─ README.md                      # 專案說明與指令總覽
├─ CLAUDE.md                      # AI 協作規則、權限與品質鐵律
├─ .gitignore                     # 開源友善忽略清單（排除素材、成片、模型與 .local 檔）
│
├─ tools/                         # 核心引擎與自動化工具（Git 追蹤）
│  ├─ studio.py                   # CLI 入口（相容舊呼叫方式，呼叫 tools/atelier/）
│  ├─ atelier/                    # 模組化核心剪輯引擎
│  │  ├─ common.py                #   共用常數、BT.709 規格、場景調色與路徑工具
│  │  ├─ audio.py                 #   配樂混音、EBU R128 響度校正、去氣口、Whisper 轉錄、Demucs 分軌
│  │  ├─ titles.py                #   Pillow 微動態字卡與 Remotion 橋接
│  │  ├─ components.py            #   可複用剪輯元件（flash_beat / chapter / brake / sound_first / quick_cuts / Remotion）
│  │  ├─ render.py                #   edit.json 接片、調色、漏光疊加與成片輸出
│  │  ├─ qa.py                    #   剪輯守則 lint、縮圖表 contact、自我驗收 review、提案制復盤 retro
│  │  ├─ nle.py                   #   DaVinci Resolve (FCPXML 1.9) 與剪映草稿匯出
│  │  ├─ workspace.py             #   專案建立、HDR/HEVC 攝入、參考片下載與拆解、素材索引
│  │  └─ cli.py                   #   CLI 參數解析與內建 selftest
│  ├─ engine/                     # 知識庫、素材理解與情緒配方引擎
│  │  ├─ perception.py            #   通用素材理解（Shot Cards：訊號/動作高光/VLM 語意/CLIP 向量）
│  │  ├─ measure_media.py         #   素材影格與色彩量測
│  │  ├─ build_knowledge.py       #   編譯 references/ 筆記與時間軸至 knowledge/
│  │  ├─ emotion.py               #   情緒配方圖編譯與安全驗證
│  │  ├─ emotion_catalog.py       #   發布 knowledge/ 索引與操作步驟對照
│  │  └─ reference_frames.py      #   參考片抽格工具
│  ├─ remotion/                   # Remotion 透明動態字卡元件（IntroCard / QuoteLine）
│  └─ models/                     # 本地 AI 模型（如 CLIP ONNX，不進 Git）
│
├─ profiles/                      # 創作者個人品味設定
│  ├─ default.example.md          #   範本（Git 追蹤）
│  └─ <name>.local.md             #   個人美學、字體、調色與禁忌清單（不進 Git）
│
├─ references/                    # 剪輯守則、靈感參考片與元件範例
│  ├─ 剪輯守則.md                  #   經過驗證的底層剪輯守則（R01–R26）
│  ├─ 情緒引擎規劃.md              #   情緒引擎設計文件
│  ├─ 情緒配方樣本.json            #   標準情緒配方範例
│  ├─ components/                 #   剪輯元件庫與預覽頁 index.html
│  ├─ _private/                    #   自留影片，AI 與知識庫都略過（不進 Git）
│  └─ <editing|music|storytelling|characters>/
│     ├─ *.md                     #   拆解筆記（Git 追蹤）
│     ├─ *.mp4                    #   參考影片（不進 Git）
│     └─ _meta/                   #   自動產生的附檔（.srt / .txt / .json / _analyze.json / _frames.jpg，不進 Git）
│
├─ knowledge/                     # 情緒引擎知識庫（索引、配方與對照表）
├─ templates/project/             # 新專案模板（brief.md + raw/ work/ out/）
│
├─ inbox/                         # 待分配毛片（不進 Git）
├─ projects/                      # 進行中的影片專案（不進 Git）
│  └─ YYMMDD-S01-主題/
│     ├─ brief.md                 #   受眾、時長、Hook、重點
│     ├─ raw/                     #   原片、錄音、照片（唯讀）
│     ├─ work/                    #   edit.json、contact/、字幕、review.md、復盤.md
│     └─ out/                     #   成片 final_S.mp4 / final_L.mp4 與文案
├─ library/                       # 共用素材庫：music / sfx / overlays / luts / fonts（大檔不進 Git）
└─ archive/                       # 結案專案、舊版文件與歷史實驗腳本（不進 Git）
```

## 快速開始

1. 安裝核心依賴（AI 進階功能如 Whisper / Demucs / CLIP 可選裝 `requirements-ai.txt`）：
   ```powershell
   pip install -r requirements.txt
   ```
2. 複製個人品味範本：
   ```powershell
   Copy-Item profiles\default.example.md profiles\me.local.md
   ```
3. 執行自檢與單元測試確認環境正常：
   ```powershell
   python -X utf8 tools/studio.py selftest
   python -X utf8 -m unittest discover -s tests -v
   ```
4. 建立新專案並開始剪輯：
   ```powershell
   python -X utf8 tools/studio.py new S 主題名稱
   ```

## 常用指令

在 `atelier-cut` 根目錄執行（每個指令皆可加 `-h` 查看完整參數）：

| 指令 | 用途 |
| --- | --- |
| `python tools/studio.py new S\|L <主題>` | 建立新專案（`S` 短影音 9:16 / `L` 長影音 16:9） |
| `python tools/studio.py ingest <資料夾> [--transcode-hevc] [--by-month]` | 偵測 HDR/HEVC 轉為標準 BT.709 SDR（原檔備份於 `_原檔備份_HEVC/`） |
| `python tools/studio.py understand projects/<專案> [--vision] [--clip]` | 通用素材理解：產出 `work/perception/shots.json` 與 `shots.md`（動作高光、音訊、調色、可選 VLM/CLIP） |
| `python tools/studio.py grab <網址> <類別>` | 用 `yt-dlp` 下載參考片（`music` / `editing` / `storytelling` / `characters`） |
| `python tools/studio.py learn <影片>` | 拆解參考片：產出 `_meta/*_frames.jpg`、切點節奏、響度與 `.md` 拆解筆記模板 |
| `python tools/studio.py contact <影片...>` | 產出標有秒數的選段縮圖表至 `work/contact/` |
| `python tools/studio.py cut <檔案>` | 偵測靜音並剪掉氣口 → `rough_cut.mp4` |
| `python tools/studio.py transcribe <檔案>` | faster-whisper 轉錄 → 繁體 `.srt` / `.json` / `.txt` |
| `python tools/studio.py analyze <檔案>` | 統計鏡頭切換節奏與平均鏡長 |
| `python tools/studio.py lint projects/<專案>/work/edit.json` | 依 `references/剪輯守則.md` 檢查 `edit.json` |
| `python tools/studio.py recipes projects/<專案>/work/edit.json` | 情緒配方檢查：已成立、可以加、缺什麼條件，並列出參考片出處（只讀，`review` 會自動附上） |
| `python tools/studio.py render projects/<專案>/work/edit.json` | 自動 `lint` → 接片（BT.709 + `scene_grade`）→ 過 `gate` 才輸出到 `out/` → 自動 `review` |
| `python tools/studio.py export <檔案> S\|L --srt ... --music ... --lut ...` | 獨立輸出成片：燒字幕、配樂、調色、微動態字卡與響度校正 |
| `python tools/studio.py fcpxml projects/<專案>/work/edit.json` | 匯出 FCPXML 1.9 時間軸，一鍵進 **DaVinci Resolve** 精雕 |
| `python tools/studio.py jianying projects/<專案>/work/edit.json` | 匯出剪映專業版草稿 |
| `python tools/studio.py gate <成片> S\|L` | 檢查成片是否符合上傳規格，不符合就回傳錯誤。`render` 和 `export` 會自動跑，DaVinci 和剪映輸出的檔要手動跑 |
| `python tools/studio.py review projects/<專案>/work/edit.json` | 產出縮圖總覽與技術驗收報告 `work/review.md`，並提醒看不清的字卡和偏綠的鏡頭 |
| `python tools/studio.py retro projects/<專案>/work/edit.json` | 產出提案確認制復盤報告 `work/復盤.md` |
| `python tools/studio.py components` | 列出所有剪輯元件並重建 `references/components/index.html` |
| `python tools/studio.py catalog` | 重建 `library/catalog.json` 素材索引 |
| `python tools/studio.py stems <歌曲> --out projects/<專案>/work` | Demucs 分離人聲、鼓、貝斯與其他樂器（加 `--two vocals` 只分人聲與伴奏） |
| `python tools/studio.py beats <音檔> [--out beats.json]` | 偵測配樂 BPM 與強拍／章節重音落點，供卡點參考 |
| `python tools/studio.py sfx <list\|init\|gen\|ai>` | 程式合成 48kHz 立體聲氛圍環境音與過場音效，`ai` 用本機 AudioLDM2 文字生音效（寫入 `library/sfx/`） |
| `python tools/studio.py clean projects/<專案> [--dry-run]` | 清理專案 `work/` 可重建中繼檔（保留 `raw/`、`out/`、`edit.json`） |
| `python tools/engine/build_knowledge.py` | 編譯 `references/` 筆記與時間軸至 `knowledge/data/` |

## 輸出與品質規格

| 項目 | 短影音（S） | 長影音（L） |
| --- | --- | --- |
| 解析度 | 1080×1920（9:16） | 1920×1080（16:9） |
| 視訊編碼 | H.264 `yuv420p`、嚴格 `BT.709 / tv`、`+faststart` | 同左 |
| 位元率 | 20 Mbps 以下 | 同左 |
| 音訊與響度 | AAC 192k、`-16` 至 `-14 LUFS`、True Peak `<= -1.0 dBFS` | 同左 |
| 字幕 | 繁體中文，每行 12 字以內（繪製前自動缺字檢查） | 繁體中文，每行 16 字以內 |

## 調色與字幕字型

- **場景分級調色（推薦）**：在 `edit.json` 開啟 `"scene_grade": true`，依鏡頭自動選擇 `sky_ocean` / `indoor_warm` / `night_neon` / `daylight_travel`，保持 BT.709 通透感。
- **LUT 套色**：`--lut` 可填資料夾名（如 `重磅電影`）、檔名（`重磅電影3`）或 `.cube` 路徑，搭配 `--lut-strength 0.5–0.8`。
- **字幕字型與樣式**：放進 `library/fonts/` 並跑 `catalog` 即可直接以 `--font` 或字卡 `style` 使用（內建 `reels_italic` 對應 `TTZhiHeiF-W4.ttf` 黃白 10° 斜體樣式，並自動透過 `cmap` + `OpenCC` 智慧處理簡碼映繁字型缺字）。
