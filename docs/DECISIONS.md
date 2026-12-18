# Decisions

C＝需求方已確認、P＝工程預設、O＝待實際確認。規格 01 的 D01–D12、UI-01、DATA-01 不重複列出。

| ID | 日期 | 決策 | 狀態 | 說明 |
|---|---|---|---|---|
| X01 | 2026-12-18 | 產品名稱 Tactovyn，取代暫名 Trading Research | C | 需求方提供品牌概念板。商標/網域查核 O |
| X02 | 2026-12-18 | 產品形態改為「Windows 桌面版本機回測 + 雲端報表後台」。雲端用 Render Free（單一 Docker image）＋ Neon Free | C（需求方指定）／P（具體平台與打包工具） | 取代 02 §7 的 VPS 網站。原因：免費主機算力不足以跑逐 tick 回測 |
| X03 | 2026-12-18 | 一份程式碼兩種模式（desktop / cloud）；自動回測在行程內背景執行緒執行，使用 DB job 表 | P | 桌面單機不需要獨立 worker。中斷的 job 標 FAILED 可重試 |
| X04 | 2026-12-18 | 雲端不採前後端分網域；DB 層同時支援 SQLite 與 PostgreSQL | P | 跨站 cookie 會被瀏覽器阻擋；桌面版用 SQLite |
| X09 | 2026-12-18 | 桌面版回測不需登入；上傳紀錄時才用受邀的雲端帳號。角色 investor / admin | P，待需求方確認 | FR-01 的調整 |
| X10 | 2026-12-18 | 上傳紀錄附引擎版本、策略版本、設定雜湊、資料集雜湊，供後台重跑比對 | P | 用戶端計算結果無法在雲端直接保證未被竄改 |
| X11 | 2026-12-18 | 「投資報表」解讀為 Manual 交易報表 | O，待需求方確認 | 規格無此名詞；Phase 1 不含實盤 |
| X05 | 2026-12-18 | accent 用品牌 Champagne Gold；warning/CHoCH 往橘色移；profit/loss 維持 05 的青綠/紅 | P，待需求方看 M0 原型核准 | 見 IMPLEMENTATION_PLAN R2 |
| X06 | 2026-12-18 | 無行情授權，M0 起使用固定 seed 的合成 tick，所有畫面與 manifest 標 SYNTHETIC | C（規格允許） | Blocker B1 |
| X07 | 2026-12-18 | 03 §3.2 的 H／§3.3 的 L 為建立 setup 的必要條件 | P | 見 R7 |
| X08 | 2026-12-18 | Manual `RUNNING` 不代表後端自走時鐘 | P | 見 R5 |
| X12 | 2026-12-18 | K 線圖庫定案 KLineChart 10.1.1（Apache-2.0），不再評估 Lightweight Charts | P，M0 POC 實測通過 | 雙圖、timestamp 十字線同步、內建線型、自訂 overlay（Fib 回撤/擴展、矩形、測距、時段、marker）、歷史分頁皆已實作並有 E2E。授權見 THIRD_PARTY_NOTICES.md |
| X13 | 2026-12-18 | 行情來源為 Exness 官網免費 Tick History（EURUSD、XAUUSD 的 Bid/Ask CSV），僅自用、不散布。行情不隨程式發行，由每台安裝自行匯入使用者下載的 zip/CSV | C（需求方指定） | 取代 X06 的長期方案；合成資料僅作開發與測試。Exness 網站載明資料為 indicative、複製需書面同意，「自用」是否涵蓋發給投資人各自下載使用，由需求方負責確認 |
| X14 | 2026-12-18 | 介面時間一律以台北時間（Asia/Taipei）顯示，儲存與計算維持 UTC | C | 使用者為台灣人 |

## 已知限制（X02）

- 桌面版：無程式碼簽章時 SmartScreen 會警告；策略程式碼在使用者電腦上無法保密；行情隨程式散布需資料商同意。
- Render Free：15 分鐘無流量休眠，喚醒約 1 分鐘；每月 750 instance hours；無持久磁碟。
- Neon Free：每專案 1 GB、每月 100 CU-hours、閒置 5 分鐘暫停。
- 平台數字為 2026-12-18 查閱官方文件所得，可能調整。
- 02 §7 的效能目標改以桌面版在使用者電腦上量測；雲端冷啟動約 1 分鐘屬平台限制。
