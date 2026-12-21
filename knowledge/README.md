# Atelier Cut 情緒引擎

[查找技法與配方](索引.md) · [逐支操作步驟](步驟對照.md) · [機器可讀的覆蓋統計](coverage.json)

## 怎麼看這次測試

兩支成片使用相同音樂、鏡頭與切點。從約 13 秒開始聽，注意 15.9 秒舞台燈光出現時，哪一版比較有期待感，哪一版像聲音突然壞掉。先分開播放再比較。這次沒有收集盲測結果。

|項目|[配方版](../experiments/recap/out/emotion.mp4)|[對照版](../experiments/recap/out/control.mp4)|
|---|---|---|
|全片響度|−15.0 LUFS|−15.1 LUFS|
|峰值|−1.7 dBFS|−2.2 dBFS|
|降音前 0.85 秒取樣|−14.35 dBFS|−14.93 dBFS|
|降音中 0.85 秒取樣|−21.84 dBFS|−12.22 dBFS|
|降音後 0.85 秒取樣|−13.39 dBFS|−14.01 dBFS|
|剪輯守則|[零提醒](../experiments/recap/work/emotion_review.md)|[零提醒](../experiments/recap/work/control_review.md)|

配樂軌在 14.7–15.9 秒設定 −30 dB，現場聲仍在。表內取樣是成片單聲道 RMS，兩版分別經輸出響度校正。中間差 9.62 dB 不代表主觀感受。兩版均為 549 個影格，影片流 30 fps，容器含音訊共 18.368 秒。

![抽格](../experiments/recap/work/small.jpg)

## 測試邊界

這是 2026Recap 的局部回歸測試。採用既有復盤指定的兩個事件檔、機翼開場和 brake 示例的五個演唱會選段。未對所有素材自動排故事。專案索引有 107 個媒體檔，另有一個 .keep。試剪只用八個影片來源，測試工程獨立於原專案。

兩個事件檔以 8 Hz 亮度差平滑找峰值，並保留前後動作。開門段 4.3–8.1 秒包含門前亮光及進入室內，揮棒段 17.9–20.9 秒含揮棒與跟隨動作。畫面不能確認是否打中球。光源、運鏡也會造成高分，峰值不等於動作語意。沒有在獨立專案評估命中率。

[事件與候選](../experiments/recap/work/events.json) · [採用理由](../experiments/recap/work/decisions.json) · [剪輯清單](../experiments/recap/work/edit.json) · [實測數據](../experiments/recap/work/validation.json)

## 接進剪輯流程

`python tools/studio.py recipes <edit.json>` 列出每組配方的狀態、位置和參考片，只讀不改剪輯。`review`（render 後自動跑）會把同一張表寫進 work/review.md。知識庫 JSON 不進 Git，新環境要先照下面重建一次。

## 重跑

在 Atelier Cut 根目錄使用現有 Python 環境，需 av、numpy、Pillow、pypdf，以及 PATH 中的 ffmpeg 和 ffprobe。重跑會更新知識庫與索引。

```powershell
python -X utf8 tools/engine/reference_frames.py
python -X utf8 tools/engine/emotion_catalog.py
```

省略 --render 只重建實驗清單。check_emotion.py 需要兩支成片，可加 --refresh 重建驗收表。驗證包括示範配方影格、負例、重疊降音、靜音、缺配樂、事件裁切、禁用提案、淡入檢查和實際音量差。配方影格測試在產生清單時執行。

## 資料契約

- sources.json 列出來源。media.json 指向各檔 metrics。影片樣本依序為來源秒數、亮度平均、亮度標準差、與前次取樣的平均絕對亮度差、R、G、B。間距依資料列 sampling 或時間戳判斷。抽樣差不能當成光流或跨片速度。靜態圖記錄尺寸與平均色。
- timelines.json 保存原始切點與逐字稿段落。語音交集採左閉右開。techniques.json 的 speech_hint 是校正文字與原逐字詞的順序比對，至少六字且覆蓋 55% 才列出。旁白和示範可能不同步。沒有教學旁白的示範只引用筆記。
- atoms.json 與 operators.json 是原子與運算字典。文字命中只是索引提示。techniques.json 區分守則、元件、母技法、教學、示範、案例與研究摘記。paper.json 是本地論文逐頁文字，判讀沿用現有研究筆記。
- relationships.json 以三元組列出關聯。shares_atoms 表示共用至少兩個原子，並非因果驗證。formulas.json 的 action 為空時只能提案。open、release、end 會調整剪輯，event、build、music_handoff、think_feel 只驗證條件，think_feel 要先在 music_cues 標 role: think 或 feel。其他八組不會自動渲染。順序由實驗腳本指定，尚無通用故事搜尋器。
- 元件示例包含原本的 lint_ignore，實驗不沿用。配樂降音在 MP4 驗證，沒有驗證剪映還原。每次更新後可查 coverage.json，檔數包括同一影片的不同附檔。
