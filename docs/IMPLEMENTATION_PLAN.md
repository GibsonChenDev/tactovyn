# Tactovyn — Implementation Plan（Phase 1）

基線：`trading-backtest-spec-v1.0`（README、01–06、CLAUDE_HANDOFF）。本文件是對規格的理解與執行計畫，不是驗收結果。
狀態標記：C＝需求方已確認、P＝工程預設、O＝待實際確認。

## 1. 對規格的理解（一句話版）

私有、受邀登入的多時間框架交易研究網站。人工回放與自動歷史回測共用同一個後端 deterministic 引擎（單一時鐘、逐 tick Bid/Ask 撮合、同一套報表）。策略是獨立、可版本化的模組，本版只有一套標記 PROVISIONAL 的候選策略 `MTF Structure CHoCH v0.1.0`。UI/UX 是 P0。

## 2. 最小架構

```text
一個 Docker image
  FastAPI（/api/v1）＋ 同網域提供 React SPA 靜態檔
  domain: market / strategy / execution / risk / backtesting / analytics   ← 純 Python，無 I/O
  infrastructure: PostgreSQL（業務、job、事件） + DuckDB 讀唯讀 Parquet（行情）
  job runner：同一份程式碼，兩種啟動方式
     - 免費主機：API 行程內的背景執行緒（DB job 表 + atomic claim）
     - Docker Compose / VPS：獨立 worker 容器（同 image）
```

- 策略只依賴 `MarketContext`（已收線 K、已確認 swing、時鐘、商品、設定），不依賴圖表、撮合、DB、UI。換策略只動 `domain/strategy/<id>/`。
- 前端只呈現與送命令；價格、時鐘、訊號、成交、統計以後端為唯一權威。
- 價格與金額以定點整數（price points）與 `Decimal` 運算，圖表轉 number 只供呈現。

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

## 4. 部署目標（需求方 2026-12-18 指定：簡單、免費、推 GitHub 就上線）

| 元件 | 選擇 | 免費方案限制（2026-12 查證） |
|---|---|---|
| Web + API | Render Free Web Service，Docker 部署，push 到 GitHub 自動部署，自帶 HTTPS | 15 分鐘無流量休眠、喚醒約 1 分鐘；每月 750 小時；無持久磁碟；無免費 background worker |
| PostgreSQL | Neon Free | 每專案 1 GB、每月 100 CU-hours、閒置 5 分鐘自動暫停 |
| 行情 Parquet | 目前為合成資料，build 時由固定 seed 產生放進 image | 真實授權資料之後放私有物件儲存，不進公開 repo |

為什麼不是「前端 Cloudflare Pages + 後端 Render」：兩個網域會變成跨站 cookie，瀏覽器會擋第三方 cookie，登入與 CSRF 都變複雜。規格 02 §6–7 要求同網域 API，所以用同一個服務同時提供 SPA 與 API，只需要部署一個東西。

與規格 02 §7 的差異（已記入 DECISIONS）：
1. 免費主機沒有獨立 worker，自動回測在 API 行程內的背景執行緒跑，仍用 DB job 表、atomic claim、heartbeat。Compose 版保留獨立 worker。
2. 免費主機 CPU/RAM 很小且會休眠。休眠或重啟中斷的 job 依規格標為 FAILED 可重試，不冒充完成。可選日期區間上限要依 M0 benchmark 與實際主機再定。
3. 02 §7 的效能目標（P95 3s/500ms）在免費主機上不保證；冷啟動約 1 分鐘屬平台限制。
4. Docker Compose + Caddy 的 VPS 部署保留為升級路徑，程式碼不分叉。

## 5. 里程碑

| M | 內容 | 主要驗收 |
|---|---|---|
| M0 | 合成 tick fixtures、匯入器與 manifest、8 TF 聚合、KLineChart POC（雙圖、Fib、時段、marker）、工作台原型、效能基線 | T01；圖表庫定案；三種 viewport 實際截圖；設計方向待需求方核准 |
| M1 | Auth、DB schema、dataset selector、session 建立與列表、design tokens、雙圖、London/NY | T13 部分、T14 部分 |
| M2 | 共用 cursor、partial bar、warm-up、Manual play/step/speed、保存恢復 | T03 |
| M3 | 逐 tick 撮合、market/limit/SL/TP、帳戶與風險、訂單表單、journal | T05–T09 |
| M4 | 策略 registry、v0.1.0、事件與結構圖層 | T04 |
| M5 | Auto job、進度/取消/重試、結果定位 | T10–T11 |
| M6 | 報表、RR 雙母體、三種 R、期望值、CSV、人工/自動比較 | T08、T12 |
| M7 | 視覺打磨、E2E、部署、備份還原、客戶手冊 | T15–T16；T17 需真實合法資料 |

每個里程碑交付：可執行程式、真實 test output、實際截圖、`docs/DECISIONS.md` 與 `docs/ACCEPTANCE.md` 更新、已知限制。

## 6. 規格審查結果

### 6.1 沒有發現會擋住開工的實質邏輯衝突

撮合順序（04 §1）、策略事件順序（03 §3.4）、D10/D11 定義彼此一致。

### 6.2 需要記錄的解讀與小問題

| # | 位置 | 問題 | 處理 |
|---|---|---|---|
| R1 | 02 §7 vs 需求方新指示 | 規格寫單一 VPS + 獨立 worker；需求方改要免費主機 | 依需求方指示，見 §4 |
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
| B1 | 沒有 Exness 行情使用權。Exness 網站載明資料為 indicative，複製需書面同意 | 只用明確標示 SYNTHETIC 的合成 fixtures；T02、T17 無法執行 |
| B2 | 沒有客戶 MT5 symbol_info、server、帳戶類型 | 商品規格為公開常見值，標 O |
| B3 | 客戶策略正式規則未定 | 策略維持 PROVISIONAL |
| B4 | Tactovyn 商標/網域未查核 | 品牌資產標 O |
