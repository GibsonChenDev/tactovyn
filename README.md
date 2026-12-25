# Tactovyn

多時間框架交易研究平台：人工回放與自動歷史回測共用同一個撮合引擎，逐筆 Bid/Ask 成交。只做離線歷史模擬，沒有實盤。

一份程式碼，兩種執行方式：

| | 桌面版（Windows） | 雲端報表後台 |
| --- | --- | --- |
| 用途 | 下載行情、人工回放、自動回測、報表 | 在瀏覽器檢視桌面版上傳的報表 |
| 登入 | 不需要 | 受邀帳號（投資人／管理者） |
| 資料 | 這台電腦（SQLite＋Parquet） | PostgreSQL；沒有行情，不重新計算 |

**策略狀態**：`MTF Structure CHoCH v0.1.0` 與 `SMC_v1 v0.1.0` 都是未校準的暫定規則，尚未用客戶的實際圖例核對。所有績效數字只供研究。SMC_v1 用改寫自開源程式的 ZigZag 找波段點，標 HH／HL／LH／LL、BOS、INVALID BOS、Liq Sweep、IDM、CHoCH 與訂單塊 OB，目前只描述結構，不下單。

## 文件

- [使用說明](docs/USER_MANUAL.md)：給使用者
- [部署、更新、備份與排錯](docs/DEPLOYMENT.md)：桌面版安裝檔、雲端後台、帳號管理
- [驗收紀錄](docs/ACCEPTANCE.md)：每個里程碑實際執行的檢查、結果與已知限制
- [決策紀錄](docs/DECISIONS.md)、[實作計畫](docs/IMPLEMENTATION_PLAN.md)
- [桌面版打包](backend/packaging/README.md)

## 開發環境

需求：Python 3.13、[uv](https://docs.astral.sh/uv/)、Node 22。

```bash
# 後端（http://localhost:8000）
cd backend
uv sync
uv run uvicorn app.main:app --port 8000

# 前端（http://localhost:5173，/api 轉到 8000）
cd frontend
npm ci
npm run dev
```

行情資料以「商品＋月份」為單位保存。建立回測時選日期，缺少的月份會自動下載；也可以在「設定」頁或用命令列預先下載（每個月一個資料集，已有的月份會跳過）：

```bash
cd backend
uv run tactovyn data download-exness --symbol EURUSD --first 2026-09 --last 2026-11
uv run tactovyn data verify exness-eurusd-202610
```

行情只供自用，不放進 repo 也不隨程式發行（`/data/` 已在 `.gitignore`）。資料集匯入後不可覆寫；跨月的回測並排讀取各月資料，結果與一次匯入相同。匯入會拒絕 ask < bid、非正價格、不在最小跳動格點上的價格與時間重疊的來源檔；缺口只回報，不補值。合成資料（`tactovyn data seed-synthetic`）只給自動化測試用，畫面上會標示。

本機試跑雲端後台：

```bash
cd frontend && npm run build
cd ../backend
TACTOVYN_MODE=cloud TACTOVYN_COOKIE_SECURE=false \
TACTOVYN_ADMIN_USERNAME=admin TACTOVYN_ADMIN_PASSWORD='至少十個字元' \
TACTOVYN_DATA_DIR=/tmp/tactovyn-cloud uv run uvicorn app.main:app --port 8020
```

## 設定（環境變數）

| 變數 | 預設 | 說明 |
| --- | --- | --- |
| `TACTOVYN_MODE` | `desktop` | `cloud` 為報表後台：需要登入，只有帳號與報表的 API |
| `TACTOVYN_DATA_DIR` | `./data`（桌面版為 `%LOCALAPPDATA%\Tactovyn`） | SQLite 資料庫、原始下載檔、記錄檔 |
| `TACTOVYN_MARKET_DATA_DIR` | `<DATA_DIR>/market` | 匯入後的行情資料集 |
| `TACTOVYN_DATABASE_URL` | 空（用 SQLite） | PostgreSQL 連線字串；雲端後台使用 |
| `TACTOVYN_ADMIN_USERNAME`／`_PASSWORD` | 空 | 雲端：第一次啟動時建立的管理者 |
| `TACTOVYN_COOKIE_SECURE` | `true` | 雲端：登入 Cookie 只走 HTTPS；本機測試才關閉 |
| `TACTOVYN_AUTO_WORKER` | `true` | 在 API 程序內執行自動回測 |
| `TACTOVYN_DATA_DOWNLOAD` | `true` | 允許在畫面上下載行情 |

## 測試

```bash
cd backend && uv run pytest && uv run ruff check . && uv run mypy app
# 同一批整合測試跑在 PostgreSQL：
TACTOVYN_TEST_PG_URL=postgresql+psycopg://user:pw@localhost uv run pytest tests/integration

cd frontend && npx vitest run && npx tsc -b && npx oxlint
cd frontend && npx playwright test --trace off   # 自動啟動桌面版與雲端後台兩個服務，使用合成資料
```

## 結構

```text
backend/app/domain/market/          時間框架與 K 線行事曆、商品規格、K 線聚合
backend/app/domain/backtesting/     撮合引擎：委託、成交、保證金、權益（人工與自動共用）
backend/app/domain/strategy/        策略（獨立、以 id＋版本註冊，共用 runner.py 的介面）；structure/ 是可重複使用的結構元件
backend/app/domain/analytics/       績效統計與 RR 分析（精確分數運算）
backend/app/application/            使用情境：回測、回放、交易、自動執行、報表、帳號、雲端報表
backend/app/infrastructure/         資料庫、行情匯入與讀取、Exness 下載、雲端連線
backend/app/api/                    HTTP 路由；routes/cloud.py 是雲端後台，其餘是桌面版
backend/app/desktop.py              桌面版啟動器；packaging/ 是打包設定
frontend/src/features/              回測列表、工作台、圖表、回放、交易、策略、報表、設定、雲端
frontend/e2e/                       端對端測試
docs/                               使用說明、部署、決策、驗收紀錄與截圖
Dockerfile, render.yaml             雲端後台的映像與 Render 設定
.github/workflows/windows-build.yml 桌面版的自動建置
```
