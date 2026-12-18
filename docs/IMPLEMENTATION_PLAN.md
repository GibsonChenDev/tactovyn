# Tactovyn — Implementation Plan（Phase 1）

基線：`trading-backtest-spec-v1.0`（README、01–06、CLAUDE_HANDOFF）。本文件是對規格的理解與執行計畫，不是驗收結果。
狀態標記：C＝需求方已確認、P＝工程預設、O＝待實際確認。

## 1. 對規格的理解（一句話版）

私有、受邀登入的多時間框架交易研究網站。人工回放與自動歷史回測共用同一個後端 deterministic 引擎（單一時鐘、逐 tick Bid/Ask 撮合、同一套報表）。策略是獨立、可版本化的模組，本版只有一套標記 PROVISIONAL 的候選策略 `MTF Structure CHoCH v0.1.0`。UI/UX 是 P0。

## 2. 最小架構（2026-12-18 需求方改為「桌面版 + 雲端報表」）

```text
桌面版（Windows .exe，投資人自己的電腦）            雲端服務（Render Free + Neon Free）
  同一份 FastAPI + React，綁定 127.0.0.1             同一份程式碼，以 cloud 模式啟動
  本機 SQLite（session、事件、交易、畫線）           PostgreSQL（帳號、已上傳的回測紀錄與報表）
  本機唯讀 Parquet 行情（自行匯入）                             不放行情、不做 tick 運算
  人工回放與自動回測都在本機跑                       登入後檢視回測報表與交易明細
  完成的回測  ── HTTPS 上傳（結果 + 設定 + 雜湊）──▶  後台可看所有投資人的紀錄
```

- 一份程式碼、兩種執行模式（`TACTOVYN_MODE=desktop|cloud`）。引擎、報表計算、報表畫面完全共用，不分叉。
- domain 層（market / strategy / execution / risk / backtesting / analytics）是純 Python、無 I/O。策略只依賴 `MarketContext`，換策略只動 `domain/strategy/<id>/`。
- 前端只呈現與送命令；價格、時鐘、訊號、成交、統計以後端為唯一權威。桌面版的「後端」就是本機行程。
- DB 以 SQLAlchemy 同時支援 SQLite（桌面）與 PostgreSQL（雲端），不使用任一方專屬語法。
- 桌面版的自動回測用行程內背景執行緒 + DB job 表；重啟時把殘留的 RUNNING 標為 FAILED，可重試。
- 價格與金額以定點整數與 `Decimal` 運算，圖表轉 number 只供呈現。
- 打包：PyInstaller 把後端與已 build 的前端包成單一程式，啟動後開啟內嵌視窗（pywebview）。Windows 安裝檔由 GitHub Actions 的 Windows runner 建置，push 後自動產出。

## 3. 依賴（鎖定版本於 lockfile）

| 層 | 選擇 |
|---|---|
| Frontend | React 19、TypeScript strict、Vite、Tailwind CSS v4、Radix primitives（shadcn 風格元件）、Lucide、Zustand、TanStack Query |
| K 線圖 | KLineChart 10.1.1（Apache-2.0）先做 POC；不合格才測 Lightweight Charts 5.x。只留一套 |
| 報表圖 | Apache ECharts（M6 才引入） |
| Backend | Python 3.13、FastAPI、Pydantic v2、SQLAlchemy 2 + Alembic、DuckDB、PyArrow、NumPy |
| DB | PostgreSQL 16 |
| 測試 | Pytest、Vitest、Playwright |
| 套件管理 | uv（Python）、npm（Node） |

不引入：Next.js、Redux、Redis、Celery、Kafka、K8s、MT5 SDK、策略 DSL。

## 4. 交付與部署

| 元件 | 選擇 | 限制 |
|---|---|---|
| 桌面版 | Windows .exe，GitHub Actions（windows-latest）建置並掛在 GitHub Releases | 未購買程式碼簽章憑證時，Windows SmartScreen 會顯示「不明發行者」。行情不隨程式發行 |
| 雲端 Web + API | Render Free Web Service，Docker，push 自動部署，自帶 HTTPS | 15 分鐘無流量休眠、喚醒約 1 分鐘；每月 750 小時；無持久磁碟 |
| 雲端 PostgreSQL | Neon Free | 每專案 1 GB、每月 100 CU-hours、閒置 5 分鐘暫停 |

雲端只存結果，資料量小，免費方案足夠。不採前後端分網域，避免跨站 cookie 被瀏覽器阻擋（規格 02 §6 要求同網域 API）。

這個改動與規格的差異（已記入 DECISIONS）：

1. FR-01：規格是「受邀帳號登入網站」。現在桌面版本機單人使用，不需登入即可回測；要上傳紀錄時才用雲端帳號登入。雲端帳號仍為受邀制，分 investor（只看自己）與 admin（看全部）。
2. FR-15 / 02 §7：Docker Compose、HTTPS、備份還原只適用雲端服務。桌面版的資料在使用者電腦，備份是匯出檔。
3. 02 §3、§7「私有唯讀行情 volume」：行情不隨程式發行。每台安裝在程式內匯入使用者自己從 Exness 官網下載的 Tick History zip/CSV（決策 X13）。程式只附合成示範資料。
4. 策略程式碼會在投資人電腦上，Python 打包檔可被還原，策略邏輯無法保密。若策略需要保密，要另行決定（例如訊號計算留在雲端）。
5. 上傳的報表是使用者電腦算出來的，雲端無法保證未被竄改。每筆上傳會帶引擎版本、策略版本、設定雜湊與資料集雜湊，後台可據此用同一資料重跑比對。是否需要強制重跑驗證待需求方決定。
6. 規格沒有「投資報表」。暫解讀為人工回放（Manual）的交易報表，與自動回測報表並列。Phase 1 仍不含實盤。
7. 我無法在目前的 Linux 環境建置或實測 Windows .exe，需靠 GitHub Actions 的 Windows runner，並由需求方在 Windows 實機驗收。

## 5. 里程碑

| M | 內容 | 主要驗收 |
|---|---|---|
| M0 | 合成 tick fixtures、匯入器與 manifest、8 TF 聚合、KLineChart POC（雙圖、Fib、時段、marker）、工作台原型、效能基線 | T01；圖表庫定案；三種 viewport 實際截圖；設計方向待需求方核准 |
| M1 | DB schema（SQLite/PostgreSQL）、雲端帳號、dataset selector、session 建立與列表、design tokens、雙圖、London/NY | T13 部分、T14 部分 |
| M2 | 共用 cursor、partial bar、warm-up、Manual play/step/speed、保存恢復 | T03 |
| M3 | 逐 tick 撮合、market/limit/SL/TP、帳戶與風險、訂單表單、journal | T05–T09 |
| M4 | 策略 registry、v0.1.0、事件與結構圖層 | T04 |
| M5 | Auto job、進度/取消/重試、結果定位 | T10–T11 |
| M6 | 報表、RR 雙母體、三種 R、期望值、CSV、人工/自動比較 | T08、T12 |
| M7 | 視覺打磨、E2E、Windows 打包、雲端報表後台與上傳、部署、備份還原、客戶手冊 | T15–T16；T17 需真實合法資料；.exe 需 Windows 實機驗收 |

每個里程碑交付：可執行程式、真實 test output、實際截圖、`docs/DECISIONS.md` 與 `docs/ACCEPTANCE.md` 更新、已知限制。

## 6. 規格審查結果

### 6.1 沒有發現會擋住開工的實質邏輯衝突

撮合順序（04 §1）、策略事件順序（03 §3.4）、D10/D11 定義彼此一致。

### 6.2 需要記錄的解讀與小問題

| # | 位置 | 問題 | 處理 |
|---|---|---|---|
| R1 | 02 §7、FR-01、FR-15 vs 需求方新指示 | 規格寫單一 VPS 網站；需求方改為桌面版 .exe 本機回測 + 免費雲端報表後台 | 依需求方指示，差異見 §4 |
| R2 | 05 §2 tokens vs Tactovyn 品牌 | 05 的 accent 是靛紫 `#818CF8`；品牌是 Champagne Gold `#E9C991`，而金色與 warning/CHoCH 的琥珀 `#FBBF24` 太接近 | accent 改品牌金；warning/CHoCH 往橘色移（`#F59E0B` 系）以保持可分辨；profit/loss 語意色不動。M0 原型請需求方核准 |
| R3 | 01 §6「不設計虛構品牌資產」 | 需求方已提供 Tactovyn 概念板（點陣圖） | 依概念板重繪幾何 T 為 SVG；概念板自註「商標與網域需另行查核」，列為 O |
| R4 | 04 §5 MFE/MAE | 「與 06 RR shadow 區分」應指 04 §6 | 視為筆誤 |
| R5 | 02 §5 Manual `RUNNING` | 播放由前端連續呼叫 advance 驅動，後端沒有自走時鐘 | `RUNNING` 表示已開始且未完成；播放/暫停是前端狀態，結果只由命令序列決定（符合 04「不因速度改變」） |
| R6 | 02 §4 週界＝週一 UTC 00:00 | 外匯週日約 21–22 UTC 開盤，週日的報價會落在前一根 W1 與一根很短的週日 D1 | 照規格預設實作並在資料頁揭露；取得 MT5 對照後另建 calendar 版本 |
| R7 | 03 §3.2 步驟 1 | H（L2 之後的 swing high）是否為建立 setup 的必要條件，文字可兩解 | 採「必要」：三點齊備才可建立 setup（規格寫「保存 L1/L2/H」）。列入策略說明頁 |
| R8 | 03 §3.1 warm-up 100 根 | 1D/1W 當 anchor 時，一個月資料不足以暖機 | 依規格顯示 WARMING_UP；首批正式資料量到位後才有意義 |
| R9 | 效能 | Python 逐 tick 迴圈在大區間可能慢 | 先量測。加速只允許「不改變 tick 順序與結果」的作法（例如無持倉無掛單時以 NumPy 找下一個 bar 邊界），並以逐 tick 參考實作對照測試 |

### 6.3 Blockers（不擋工程，擋正式驗收）

| ID | 內容 | 影響 |
|---|---|---|
| B1 | 已解除（2026-12-18）：已從 Exness 公開下載站取得真實 Tick History 並驗證匯入 | 仍缺 MT5／TradingView 對照，T02 未測 |
| B2 | 沒有客戶 MT5 symbol_info、server、帳戶類型 | 商品規格為公開常見值，標 O |
| B3 | 客戶策略正式規則未定 | 策略維持 PROVISIONAL |
| B4 | Tactovyn 商標/網域未查核 | 品牌資產標 O |
| B5 | 沒有程式碼簽章憑證 | .exe 會觸發 SmartScreen 警告 |
| B6 | Exness 條款：資料為 indicative、複製需書面同意 | 採「使用者各自下載自用」模式；是否合乎條款由需求方確認 |
