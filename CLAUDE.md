# Atelier Cut — AI 驅動的自我進化剪片工作室

剪長影音與短影音的工作區（開源友善架構）。CLI 入口在 `tools/studio.py`（核心模組位於 `tools/atelier/`，知識與情緒引擎位於 `tools/engine/`）。

## 核心運作哲學
1. **吸收再創作（不過度炫技）**：每次開剪前，AI 必須先讀取：
   - `profiles/*.local.md`（若無則讀 `profiles/default.example.md`）— 掌握創作者的個人品味、美學原則與禁忌清單
   - `references/剪輯守則.md` — 掌握經過驗證的底層守則
   - `references/` 內的參考片拆解筆記與教學 — 依據當下素材與情緒**靈活運用，絕不生搬硬套或過度炫技**
   - 每支片都要留**參考片使用紀錄**：開剪前挑 3–5 個適合的技巧寫進 `edit.json` 的 `refs`，剪完標上成片秒數，沒用上的寫 `skipped` 原因。格式：`{"note": "editing/某筆記.md", "quote": "照抄筆記原文一句", "skill": "技巧", "why": "為什麼適合這支片", "at": [12.4]}`。`lint` 的 `L12` 會核對，`review` 會列成表。
2. **任何素材都能進場**：
   - 使用者把毛片丟進 `inbox/` 或 `projects/<專案>/raw/`，可用 `python tools/studio.py ingest <資料夾>` 自動把 HEVC/HDR 轉成標準 `BT.709` SDR（原檔安全備份於 `_原檔備份_HEVC/`，絕不刪除）。
   - 使用者把小紅書／YouTube／B站參考片或教學丟進 `references/`，用 `python tools/studio.py learn <影片>` 抽縮圖（存於 `_meta/`）、量節奏與響度，寫成拆解筆記供後續吸收。
3. **導演提案制與審美對照（不被既有品味鎖死）**：
   - 讀完 `work/perception/shots.json` 後，AI 不只是「被動聽令剪輯」，而是主動站在**創意總監 / 共同導演**的角度：
     - 必要時提供**兩種視角提案**（例如「貼近直覺版」vs「風格突破／反常規結構版」），並說明背後的剪輯邏輯與情緒效果。
     - 審片微調時，若使用者的要求可能削弱張力或流於俗套，AI 應誠實指出代價並給出更高級的替代方案，讓雙方在對照中共同拉高審美上限。
4. **每次結案必覆盤（提案確認制）**：
   - 成片交付後執行 `python tools/studio.py retro projects/<專案>/work/edit.json` 產出 `work/復盤.md`，包含**國際標準客觀評分**與**編號升級提案**。
   - **經使用者勾選確認後**，AI 才把同意的提案升級進 `references/剪輯守則.md`、`profiles/*.local.md` 或 `tools/atelier/`，讓下一次剪輯持續進化。

## 目錄與權限

| 路徑 | 放什麼 | Git 追蹤 | AI 權限 |
| --- | --- | :---: | --- |
| `tools/studio.py` & `tools/atelier/` | 核心剪輯引擎（CLI、渲染、音訊、字卡、QA、NLE 匯出） | 追蹤 | 提案確認後優化 |
| `tools/engine/` | 知識庫編譯、媒體量測與情緒配方引擎 | 追蹤 | 提案確認後優化 |
| `tools/remotion/` | Remotion 透明動態字卡元件（`node_modules/` 忽略） | 追蹤原始碼 | 提案確認後優化 |
| `tools/models/` | 本地 AI 權重（如 CLIP ONNX） | 忽略 | 只讀 |
| `profiles/` | `default.example.md`（範本）與 `*.local.md`（個人品味） | 只追範本 | 只讀；確認後更新 |
| `references/` | `剪輯守則.md`、拆解筆記 `.md`、參考片與 `_meta/` 附檔 | 只追 `.md` 與範例設定 | 讀＆寫筆記 |
| `references/_private/` | 使用者自留或封存的影片，不算參考片 | 忽略 | **不讀、不搜尋、不分析、不引用**；使用者當次點名某個檔案才可開啟 |
| `knowledge/` | 情緒引擎索引與文件（自動編譯產物統一收於 `knowledge/data/`，不進 Git） | 只追文件 | 由 `tools/engine/` 重建 |
| `templates/project/` | 新專案模板 | 追蹤 | 改模板前先問 |
| `inbox/` | 待分配毛片 | 忽略 | 只讀；開案時搬進 `raw/` |
| `projects/YYMMDD-S01-主題/` | `brief.md`、`raw/`（唯讀）、`work/`、`out/` | 忽略 | `raw/` 嚴禁修改刪除 |
| `library/` | 共用音樂、音效、LUT、字型（大檔不進 Git） | 忽略 | 只讀；新增後跑 `catalog` |
| `archive/` | 結案歸檔與歷史實驗腳本 | 忽略 | 只讀 |

## 核心工作流與指令
- `python tools/studio.py new S|L <主題>` — 建立新專案
- `python tools/studio.py ingest <raw資料夾> [--transcode-hevc] [--by-month]` — HEVC/HDR 轉 BT.709 SDR（原檔備份）
- `python tools/studio.py understand projects/<專案> [--vision] [--clip]` — 通用素材理解，產出 `work/perception/shots.json` 與 `shots.md`（含動作高光、音訊、調色建議、可選 VLM 視線/情緒/個資標註與 CLIP 向量）
- `python tools/studio.py learn <參考影片>` — 拆解小紅書／YouTube／本地參考片（附檔寫入 `_meta/`）
- `python tools/studio.py contact <影片...>` — 產出選段縮圖表
- `python tools/studio.py recipes projects/<專案>/work/edit.json` — 情緒配方檢查（只讀）：已成立、可以加、缺什麼條件與參考片出處；render 前先看一次，當提案素材，不當必填清單
- `python tools/studio.py render projects/<專案>/work/edit.json` — 自動 `lint` → 接片（強制 `BT.709/tv` + `scene_grade`）→ 輸出（微動態字卡 + 3D Foley J-Cut + `loudnorm`）→ 自動 `review`
- `python tools/studio.py fcpxml projects/<專案>/work/edit.json` — 匯出 FCPXML 1.9 時間軸，1 鍵進 **DaVinci Resolve** 精雕
- `python tools/studio.py jianying projects/<專案>/work/edit.json` — 匯出剪映草稿
- `python tools/studio.py retro projects/<專案>/work/edit.json` — 產出提案確認制 `work/復盤.md`
- `python tools/studio.py stems <歌曲> --out projects/<專案>/work` — Demucs 分離人聲／鼓／貝斯／伴奏
- `python tools/studio.py beats <音檔> [--out beats.json]` — 偵測配樂 BPM 與強拍／章節重音落點
- `python tools/studio.py sfx <list|init|gen|ai>` — 程式合成氛圍環境音與過場音效，`ai` 用本機 AudioLDM2 文字生音效（支援 `ambience` 軌與 `lp`/`hp`/`pan` 空間音場）
- `python tools/studio.py clean projects/<專案> [--dry-run]` — 清理 `work/` 可重建中繼檔（保留 `raw/`、`out/`、`edit.json`）
- `python tools/studio.py selftest` — 執行核心工具單元自檢（完整測試：`python -m unittest discover -s tests -v`）

## 輸出與品質鐵律
- 規格：`S = 1080×1920`、`L = 1920×1080`；H.264 `yuv420p`、嚴格 **`BT.709 / tv`**、AAC `192k`、`+faststart`、響度 `-16..-14 LUFS`、Peak `<= -1.0 dBFS`。
- 字幕一律繁體中文，繪製前自動檢查缺字；絕不刪除任何原始素材檔。
