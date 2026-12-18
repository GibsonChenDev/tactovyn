# Acceptance evidence

只記錄實際執行過的結果。沒有執行的項目標為「未測」。

## M0 — Data & Chart/UX POC（2026-12-18）

環境：Linux x86_64、4 vCPU、15 GB RAM；Python 3.13.18；Node 22.23.5；Chromium（Playwright）。

### 執行過的指令與結果

| 指令 | 結果 |
|---|---|
| `cd backend && uv run pytest` | 44 passed |
| `cd backend && uv run ruff check . && uv run mypy app` | 無錯誤 |
| `cd frontend && npx vitest run` | 17 passed（3 檔） |
| `cd frontend && npx tsc -b && npx oxlint` | 無錯誤 |
| `cd frontend && npx playwright test --trace off` | 15 passed |
| `cd backend && uv run python scripts/benchmark_m0.py` | 見下方效能基線 |

### 測試矩陣對應

| ID | 狀態 | 證據 |
|---|---|---|
| T01 | 通過（合成與手算 fixtures） | `backend/tests/unit/test_timeframe_and_bars.py`、`backend/tests/integration/test_importer.py`：8 TF 邊界、日/週界、月/年跨界、休市不補 K、缺口回報與 INCOMPLETE 標記、同 timestamp 保留來源順序、亂序穩定排序、來源重疊拒絕、非法價格/時間拒絕且不落地、hash 與不可覆寫、zip 匯入 |
| T02 | 未測 | 沒有真實 Exness 樣本與 MT5/TradingView 對照（Blocker B1、B2） |
| T13 | 部分 | 已測：雙圖、8 TF 切換不影響另一張圖、Fibonacci 計算、Undo/Redo、圖層開關、美英 DST 不同步的三週（`sessions.test.ts`）。未做：畫線持久化與重載（M1）、策略事件圖層（M4） |
| T15 | 部分 | 1440×900、1280×720、1024×768 的深/淺色實際截圖在 `docs/screenshots/m0/`，每張都驗證無整頁捲動。API 斷線與 K 線載入失敗的錯誤狀態可重試。未做：200% zoom、其餘頁面 |
| 其餘 | 未開始 | 屬 M1–M7 |

### 圖表庫 POC 結論

KLineChart 10.1.1（Apache-2.0）定案，未再測 Lightweight Charts。

| 需求 | 結果 |
|---|---|
| 雙圖、各自 8 TF | 可行，已實作 |
| 以 timestamp 同步十字線（不同 TF） | 可行，已實作 |
| 內建線型：線段、射線、水平射線、垂直線、平行通道 | 直接使用 |
| Fibonacci 回撤（可顯示價位）、擴展（A/B/C） | 內建 fibonacciLine 不含擴展，兩者都改以自訂 overlay 實作 |
| 矩形、測距（價差、Pips、%、K 棒數、時間）、水平線價位標籤 | 自訂 overlay |
| London/NY 時段底色與開收盤線 | 自訂 overlay，依可見範圍繪製 |
| Marker（時間/價位錨定的標籤） | 自訂 overlay |
| 向左捲動分頁載入歷史 | data loader，已有 E2E |
| Undo/Redo、刪除、隱藏、清除 | 由應用層 store 管理，圖表只負責繪製 |
| 尚未實作（M1 起） | 文字、箭頭、Long/Short Position 工具、鎖定、Fib levels 自訂與反轉、畫線持久化、時間視窗同步開關 |

### 效能基線（合成資料，上述機器）

| 項目 | EURUSD | XAUUSD |
|---|---|---|
| 一個月 tick 數（合成密度，非 Exness 實際密度） | 1,610,424 | 3,171,053 |
| CSV 大小 | 99 MB | 202 MB |
| Tick Parquet（zstd） | 10.5 MB | 26.9 MB |
| 8 TF K 線 Parquet | 0.79 MB | 1.13 MB |
| 匯入 + 8 TF 聚合 | 0.8 s | 1.5 s |
| 匯入時行程峰值記憶體 | 約 0.7 GB | 約 1.4 GB |
| 純 Python 逐 tick 迴圈（引擎下限） | 0.14 s | 0.28 s |
| 讀 1000 根 1m K（DuckDB） | 中位數 9.4 ms、P95 13.2 ms | 中位數 9.1 ms、P95 13.7 ms |

- 雙圖初次載入（dev server、localhost、10 次）：中位數 436 ms、最大 541 ms。切換 TF 45–86 ms。
- 以上不含真實網路延遲，也不是在使用者電腦上量的。匯入時的記憶體用量偏高，若要在記憶體較小的電腦匯入多個月，需要改成分批讀取（列入 M1 評估）。
- 完整引擎（撮合、策略、RR）的速度要到 M3–M5 才能量。

### 已知限制

1. 所有行情都是合成資料，畫面與 manifest 皆標示 SYNTHETIC。交易時段、點差、密度是假設值。
2. 匯入器依 Exness 公開的欄位（Timestamp、Bid、Ask，UTC）實作，但還沒用真實下載檔驗證過。
3. `/api/v1/poc/bars` 是無登入、無 cursor 限制的原型端點，預設關閉（`TACTOVYN_ENABLE_POC_API=1` 才開）。M1/M2 會以 session 端點取代並移除。
4. 「日高／日低標記」只是用已載入的 K 線示範 marker 圖層，不是策略訊號。M4 由策略事件取代。
5. 畫線只存在記憶體，重新整理會消失。
6. 設計方向（品牌金主色、警示色偏橘）尚待需求方看畫面核准。
7. 尚未有 Docker、桌面打包、雲端服務、登入。

## 真實行情驗證（2026-12-18，M0 補充）

需求方核准把 `ticks.ex2archive.com` 加入開發環境的網路允許清單後，直接從 Exness 公開下載站取得真實 Tick History。

| 指令 | 結果 |
|---|---|
| `uv run tactovyn data download-exness --symbol EURUSD --first 2026-09 --last 2026-11` | 2,895,387 ticks；15 個缺口，非預期 0 |
| `uv run tactovyn data download-exness --symbol XAUUSD --first 2026-09 --last 2026-11` | 20,908,892 ticks；65 個缺口，非預期 2；約 52 秒（含下載） |
| `cd backend && uv run pytest` | 51 passed |
| `cd frontend && npx playwright test --trace off` | 15 passed（E2E 改用獨立的合成資料目錄與連接埠，不受安裝的行情影響） |

真實檔的發現：

1. 檔案格式與匯入器預期一致：`"Exness","Symbol","Timestamp","Bid","Ask"`，時間為 UTC 並帶 `Z`，每月一個 zip 內含一個 CSV。另外也用 2025-03 兩個商品驗證過。
2. EURUSD 2026-09 至 11 有 235,193 列價格帶浮點雜訊（例如 `1.1574200000000001`）。匯入器會貼回 tick 格點並把列數記在 manifest 的 `float_noise_rows`；真正落在兩個 tick 之間的價格（偏離超過 0.001 tick）仍然拒絕。
3. XAUUSD 的 2 個非預期缺口是 2026-09-07（美國勞動節）與 2026-11-26（感恩節）提早收盤，各約 3.5 小時。系統照設計回報且把重疊的 K 線標為 INCOMPLETE，沒有隱藏。
4. XAUUSD 真實密度約每月 700 萬 ticks，是合成資料的兩倍多。之前的效能基線低估了 XAUUSD。
5. 下載站沒有標示報價組（quote group），Exness 也說明資料為 indicative、不對應單一交易伺服器。與客戶 MT5 的對照（T02）仍未做。

T02 仍為未測：沒有 MT5 或指定 TradingView feed 的對照資料。
