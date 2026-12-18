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
3. `/api/v1/poc/bars` 是無登入、無 cursor 限制的原型端點，預設關閉（`TACTOVYN_ENABLE_POC_API=1` 才開）。**已於 M1 移除**，改為 session 端點（只回傳回放位置之前已收線的 K 線）。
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


---

## M1 Foundation（2026-12-18）

範圍：DB schema（SQLite／PostgreSQL）、dataset selector、回測 session 建立與列表、設計 tokens、雙圖接上 session、London/NY、策略頁、設定頁。雲端帳號登入**未做**，移到雲端服務階段（見已知限制）。

### 實際執行的檢查

| 檢查 | 指令 | 結果 |
|---|---|---|
| 後端測試 | `uv run pytest` | 73 passed（移除 2 項原型端點測試後） |
| 後端 session 測試於 PostgreSQL 16 | `TACTOVYN_TEST_PG_URL=… uv run pytest tests/integration/test_sessions_api.py` | 24 passed（於移除原型端點前執行；之後該檔只增加斷言，未在 PostgreSQL 重跑） |
| 後端 lint／型別 | `ruff check .`、`ruff format --check .`、`mypy app` | 全部通過 |
| 前端單元測試 | `npx vitest run` | 29 passed |
| 前端型別／lint／build | `npx tsc -b`、`npx oxlint`、`npm run build` | 通過（build 有 chunk 超過 500 kB 的警告） |
| 端對端 | `npx playwright test --trace off` | 35 passed（首輪 32／35，修正 3 項後全數重跑通過） |

端對端首輪失敗的 3 項與修正：(1)(2) 畫線變更後、寫入前的 0.6 秒內狀態仍顯示「已儲存」，改為立即顯示「儲存中」；(3) 斷線後按一次「重試」只重抓 session，改為一次重抓頁面需要的全部資料。

### 測試矩陣對應

- **T13（部分）**：非本人的 session 回 404；K 線端點只回傳 `close_utc_ms <= 回放位置` 的 K 線。端對端另在瀏覽器收集所有 `/bars` 回應（含 1m 往前翻頁與 4H／1D／1W），最大收線時間不超過回放位置。登入與雲端權限未測。
- **T14（部分）**：重送同一 `command_id` 回傳同一 session；端對端模擬「伺服器已處理但回應遺失」後重送，列表只增加 1 筆。
- **T15（部分）**：1440×900、1280×720、1024×768 × 深／淺色，回測列表、新增回測 dialog、工作台皆無整頁溢出，dialog 的送出按鈕都在可視範圍。200% zoom 未測。
- T02 仍未測（需要 MT5／TradingView 對照資料）。

### 畫面證據（`docs/screenshots/m1/`）

- 合成資料（端對端自動產生）：`backtests-*`、`new-manual-*`、`new-auto-*`、`new-advanced-*`、`workspace-*`、`strategy-*`、`settings-*`。
- 真實 Exness 資料（單一來源伺服器 + build 後的前端）：`real-backtests.png`、`real-new-backtest-xauusd.png`、`real-workspace-xauusd.png`、`real-workspace-xauusd-notices.png`。

### 已知限制

1. 回放尚未實作（M2）：工作台只顯示起日之前的歷史，畫面上有說明；沒有放置無作用的播放按鈕。
2. 可以建立自動回測，但還不能執行（M5），dialog 與工作台都有說明。
3. 策略訊號偵測未實作（M4）：策略頁顯示規則文字並標明「偵測開發中」，工作台沒有策略標記。
4. 「已實現報酬」欄目前一律顯示 —，因為還沒有成交引擎（M3）。
5. 沒有登入；所有 session 屬於本機使用者。雲端帳號與報表上傳在雲端服務階段。
6. 程式內下載行情尚未實作，沒有資料時畫面顯示 CLI 指令。
7. 新增回測的暖機不足提醒是估算（以 5/7 交易時間推估），建立後由伺服器回報實際根數。
8. 日期輸入框的顯示格式跟隨作業系統／瀏覽器語系；測試環境顯示為 mm/dd/yyyy，未在繁中 Windows 實機確認。
9. 繪圖工具仍缺：文字、箭頭、Long/Short Position、鎖定、Fib level 編輯、時間視窗同步開關。
10. M0 的「日高／日低標記」示範已移除（規格外）；標記圖層保留給策略事件使用。


---

## M2 Replay（2026-12-18）

範圍：共用回放時鐘、未收線（partial）K 線、暖機歷史、人工播放／暫停／單步／每步長度／速度、保存與恢復。

### 實際執行的檢查

| 檢查 | 指令 | 結果 |
|---|---|---|
| 後端測試 | `uv run pytest` | 88 passed |
| session + 回放測試於 PostgreSQL 16 | `TACTOVYN_TEST_PG_URL=… uv run pytest tests/integration/test_replay_api.py tests/integration/test_sessions_api.py` | 全數通過（exit 0） |
| 同時指令測試重複執行 | 同一測試 SQLite 12 次、PostgreSQL 6 次 | 全部通過 |
| 後端 lint／型別 | `ruff check .`、`ruff format --check .`、`mypy app` | 通過 |
| 前端單元測試 | `npx vitest run` | 36 passed |
| 前端型別／lint／build | `npx tsc -b`、`npx oxlint`、`npm run build` | 通過 |
| 端對端 | `npx playwright test --trace off` | 45 passed（首輪 44／45，見下） |

端對端最後一次完整執行之後只改了頁尾一行文字（時區標示的括號），之後只跑了 `tsc`，沒有再重跑端對端。

### T03 對應（1H partial bar 不見未來高低；拒絕未揭露行情；step 粒度與播放速度一致）

- **未收線 K 線不含未來價格**：測試找出「最高價出現在後半小時」的一個小時，走到該小時的 30 分，檢查 8 個週期的 partial bar 都等於以**原始 tick**（不經 K 線檔）獨立聚合到回放位置為止的 OHLC，且 1H 的 high 低於整根的 high。
- **API 拒絕未揭露行情**：所有 `/bars` 與 `/advance` 回應的 K 線收線時間都不超過回放位置；端對端在播放中途切換週期時也逐一檢查，沒有任何一筆超過。
- **步長與速度不影響結果**：1m×240 與 4H×1、30m×2 與 1H×1、5m×3 與 15m×1，以及一次批次送出，三種走法的回放位置與 8 個週期的 K 線完全相同。播放就是連續的單步（同一條路徑，一次只送一個請求）。
- **圖表與伺服器一致**：端對端直接讀取圖表物件內的資料，與 API 提供的資料逐根比對（單步後、播放中切換週期後、重新整理後、斷線重試後、落後視窗追上後）。
- warm-up 不下單：尚無下單功能，留待 M3 驗證。

### T14 對應（重複命令安全）

- 同一 `command_id` 重送回傳原結果，不再前進；同 id 不同內容回 409。
- 過期的 `expected_revision` 回 409；兩個同時送出的指令恰好一個生效。
- 端對端：伺服器已前進但回應遺失，再按一次只前進一步（revision 維持 1）。

### 這個里程碑發現並修正的問題

1. **建立後立刻讀取可能 404**：以真實伺服器量測時，`POST /sessions` 回 201 後緊接著的請求偶發 404，原因是交易在回應送出之後才 commit。已改為回應前 commit，並加上回歸測試（還原修正時該測試會失敗）。TestClient 與先前的端對端都沒有抓到這個問題。
2. 端對端首輪失敗 1 項：點過工具列按鈕後按 Space 不會播放／暫停（焦點留在按鈕上）。依規格 05 §6 改為只在輸入框與 dialog 中不攔截。
3. London／NY 時段底色在 4H 以上只剩密集的邊界線，改為只在 1H 以下顯示。

### 效能（4 vCPU 容器，真實 Exness 資料，本機 HTTP，各 60 次）

| 動作 | 中位數 | p95 |
|---|---|---|
| EURUSD 前進 1 根 1m（回傳 1H＋30m 增量） | 37.9 ms | 45.3 ms |
| EURUSD 前進 1 根 1H | 19.7 ms | 26.5 ms |
| XAUUSD 前進 1 根 1m | 37.6 ms | 46.5 ms |
| XAUUSD 前進 1 根 1H | 12.9 ms | 16.4 ms |

瀏覽器實測：EURUSD 以「每步 30m、10x」播放 88 步用了 8.7 秒（約每秒 10 步，符合設定）。

### 畫面證據（`docs/screenshots/m2/`）

`replay-stepped-*`、`replay-playing-*`、`replay-completed-*`、`replay-1280x720-dark.png`、`replay-1024x768-dark.png`（合成資料，端對端產生）；`real-replay-playing-eurusd.png`、`real-replay-paused-eurusd.png`（真實 Exness 資料）。

### 已知限制

1. 回放位置固定落在 1 分鐘邊界；最小步長是 1 根 1m K 線。M3 成交引擎會在每一步內逐筆處理 tick，但畫面不提供逐 tick 單步。
2. 速度以「每秒幾根所選步長的 K 線」定義（1x／2x／5x／10x），實際速度受伺服器回應時間限制，不會為了趕速度而跳過資料。
3. 回放只能前進；已揭露的歷史可以拖曳回看。要重來請用「複製設定」另開新回測。
4. 沒有獨立的「現在位置」垂直線，最後一根 K 線即為目前位置。
5. 速度與步長的選擇不會保存，重新整理後回到 1m／1x。
6. 資料集內容變動後，該 session 會拒絕繼續前進（避免混用兩份歷史），目前沒有修復流程，只能另開新回測。
7. 淺色主題的回放畫面沒有另外截圖。

## M3 成交引擎與模擬下單（2026-12-18）

人工回放現在可以下單：市價與限價、必填停損停利、依餘額 3% 計算手數、保證金檢查、手動平倉與撤單，帳戶與持倉即時更新。引擎是獨立模組（`backend/app/domain/backtesting/engine.py`），M5 的自動回測會用同一個。

### 實際執行的檢查

| 檢查 | 結果 |
|---|---|
| 後端 `pytest`（SQLite） | 198 項通過（引擎 82、交易 API 24、tick 讀取 3，其餘為既有測試） |
| 交易、回放、session 整合測試在 PostgreSQL 16 | 63 項通過 |
| `ruff check`、`ruff format --check`、`mypy --strict` | 無問題 |
| 前端 `vitest` | 48 項通過 |
| `tsc -b`、`oxlint`、`vite build` | 無問題 |
| Playwright 端對端（合成資料，真實後端） | 57 項通過（新增 12 項交易流程） |

端對端最後一次完整執行之後，只改了三處文字與截圖等待時間，並重跑了受影響的 4 項（通過）；沒有再重跑全部 57 項。

### 測試矩陣對應

- **T05 成交**：市價買賣在送出後的下一筆報價成交（買 Ask、賣 Bid），送出當下不成交；買賣限價只在對應一側到價時成交，成交價是該筆報價（可能優於限價）；未成交、撤單都有紀錄。整合測試以原始 tick 檔獨立找出「應該成交的那一筆」，與 API 結果逐一比對時間與價格。
- **T06 出場**：多單以 Bid、空單以 Ask 判斷與成交；同一分鐘內先到停損或先到停利由 tick 順序決定（兩種順序各一個案例）；跳空以第一筆可成交報價成交；成交當下已越過自己的停損則在同一筆報價平倉，損益保留、初始風險標為無效；手動平倉遇到同筆報價已停損，只平倉一次並回報。
- **T07 手數與保證金**：規格範例 EURUSD 30 pips → 1.00 手／風險 300／保證金 1,100；XAUUSD 500 pips → 0.60 手／保證金 2,400；虧損後餘額 9,700 → 預算 291、0.97 手。手數只會向下取，不會自動縮小超過上限的手數；停損停利方向錯誤、零距離、低於最小手數、超過上限、保證金不足、淨值不大於 0 都會拒絕並說明原因。成交時會再檢查一次保證金（含點差造成的立即浮虧），市價與限價各有案例。
- **T08（部分）**：淨值以可平倉的一側計價；逐筆 tick 追蹤淨值最大回撤，已實現餘額回撤另計。連續停損、Profit Factor 等統計屬於 M6。
- **T09 期末**：回測到迄日時，未成交的委託標為「到期未成交」，仍持倉的交易標為「期末未平倉」，沒有出場價、沒有已實現損益，餘額不變；另外記下期末報價與未實現損益供參考。迄日落在休市時，送出的市價單不會用到之後的報價。
- **T03 補充（步長不影響結果）**：同一組委託在相同時間點送出，中間分別用 1m×240、1H×4、4H×1 前進，交易、帳戶數字與權益取樣完全相同。引擎測試另以 40 組隨機情境（共約 990 筆成交、270 次停損、290 次停利、350 次手動平倉、55 次保證金不足）與「一筆一筆處理」的對照實作比較，並驗證任意切分批次結果不變。
- **T14 補充**：下單、撤單、平倉都帶 `command_id` 與 `expected_revision`。重送不會多一張單；過期的畫面不能下單；兩個同時送出的委託恰好一個成立。端對端：伺服器已收單但回應遺失，再按一次仍只有一張單。

### 端對端涵蓋的操作

市價單由試算到成交、帳戶數字與伺服器一致；無效委託顯示原因且表單保留；限價掛單與確認後撤單；確認後平倉與交易紀錄；播放中下單會先暫停；回應遺失後重送；在圖表上點選價格；期末狀態；自動回測沒有下單面板；1440×900、1280×720、1024×768 深淺色皆無整頁捲動，送出按鈕始終在畫面內。

### 效能（4 vCPU 容器，真實 Exness 資料，本機 HTTP，各 30 次中位數）

| 動作 | EURUSD | XAUUSD |
|---|---|---|
| 前進 1 根 1m，沒有持倉 | 28.5 ms | 36.6 ms |
| 前進 1 根 1m，有持倉 | 34.4 ms | 37.2 ms |
| 前進 1 根 1H，有持倉 | 20.4 ms | 21.8 ms |
| 一次前進 5 天，有持倉 | 286 ms | 137 ms |

第一版每步重新解碼 Parquet，有持倉時要 150 ms；改為保留最近用到的 tick 區塊後降到上表數字。

### 畫面證據（`docs/screenshots/m3/`）

`real-eurusd-*`、`real-xauusd-*` 為真實 Exness 資料上的實際操作；其餘由端對端在合成資料上產生（`ticket-ready`、`ticket-rejected`、`position-open`、`trade-closed`、`period-ended`、`trading-<尺寸>-<主題>`）。

### 已知限制

1. 成交後的停損停利不能修改，沒有部分平倉與移動停損（規格 04 §2 第一版範圍）。
2. 不模擬券商強制平倉；淨值不大於 0 時只阻止新倉。
3. 商品規格（合約大小、手數級距、上限 200 手）是公開常見值，尚未以客戶的 MT5 實際規格驗證。
4. 回放位置在 1 分鐘邊界，所以委託最快在下一分鐘內的第一筆報價成交，畫面在該步結束後才顯示。
5. 圖表上相近的價位標籤會重疊；同一根 K 線內進出的交易，進出場標記也會重疊。
6. 表格列出最近 500 筆委託與交易；圖表標記最近 200 筆交易。點選交易會把圖表捲到進場時間，尚未做報表頁的跳轉。
7. 期末未平倉的交易結束後，帳戶列的淨值等於餘額；含未實現的期末淨值會在 M6 報表中另外標示。
8. 底部表格高度固定，不能拖曳調整。手機寬度可以查看，但不適合下單。
9. 尚未驗證：200% 縮放、繁體中文 Windows、Windows 安裝檔、雲端服務。
