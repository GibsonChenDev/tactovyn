# Tactovyn

多時間框架交易研究平台：人工回放與自動歷史回測共用同一個引擎。Phase 1 只做離線歷史模擬，沒有實盤。

目前進度：**M0（資料與圖表 POC）**。策略、撮合、報表尚未實作。詳見 [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md)、[docs/DECISIONS.md](docs/DECISIONS.md)、[docs/ACCEPTANCE.md](docs/ACCEPTANCE.md)。

## 需求

- Python 3.13、[uv](https://docs.astral.sh/uv/)
- Node 22、npm

## 啟動（開發）

```bash
# 1. 後端依賴與行情（見下節）
cd backend
uv sync
uv run tactovyn data download-exness --symbol EURUSD --first 2026-09 --last 2026-11

# 2. API（M0 原型需要開啟 POC 端點）
TACTOVYN_ENABLE_POC_API=1 uv run uvicorn app.main:app --port 8000

# 3. 前端
cd ../frontend
npm ci
npm run dev        # http://localhost:5173
```

## 真實行情（Exness Tick History）

```bash
cd backend
# 從 Exness 公開下載站抓指定月份並匯入成一個資料集
uv run tactovyn data download-exness --symbol EURUSD --first 2026-09 --last 2026-11
uv run tactovyn data download-exness --symbol XAUUSD --first 2026-09 --last 2026-11

# 或匯入自己下載好的 zip／CSV
uv run tactovyn data import my-eurusd-2025-03 /path/Exness_EURUSD_2025_03.zip \
  --symbol EURUSD --provider Exness --quote-group "<報價組>" --permission UNVERIFIED
uv run tactovyn data verify my-eurusd-2025-03
```

行情僅供自用，不放進 repo 也不隨程式發行（`/data/` 已在 .gitignore）。資料集不可覆寫；要更新請用新的 id。匯入會拒絕 ask < bid、非正價格、不在 tick 格點上的價格、沒有 UTC 標記的時間，以及時間重疊的來源檔。缺口只會回報，不會補值。

合成資料（`tactovyn data seed-synthetic`）只給自動化測試用。

## 測試

```bash
cd backend && uv run pytest && uv run ruff check . && uv run mypy app
cd frontend && npx vitest run && npx tsc -b && npx oxlint
cd frontend && npx playwright test --trace off     # 會自動啟動後端與前端
cd backend && uv run python scripts/benchmark_m0.py
```

## 結構

```text
backend/app/domain/market/            時間框架與 K 線行事曆、商品規格、K 線聚合（純運算）
backend/app/infrastructure/marketdata 匯入器、manifest、合成資料產生器、唯讀讀取
backend/app/api, main.py, cli.py      API 與管理 CLI
frontend/src/features/chart/          圖表、自訂 overlay、時段、繪圖計算與狀態
frontend/src/features/workspace/      工作台版面
frontend/src/shared/                  design tokens、UI 元件、API client
docs/                                 計畫、決策、驗收證據、截圖
```
