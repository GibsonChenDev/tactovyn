# Tactovyn

多時間框架交易研究平台：人工回放與自動歷史回測共用同一個引擎。Phase 1 只做離線歷史模擬，沒有實盤。

目前進度：**M0（資料與圖表 POC）**。策略、撮合、報表尚未實作。詳見 [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md)、[docs/DECISIONS.md](docs/DECISIONS.md)、[docs/ACCEPTANCE.md](docs/ACCEPTANCE.md)。

> 內附資料是程式產生的合成資料（SYNTHETIC），不是真實行情。

## 需求

- Python 3.13、[uv](https://docs.astral.sh/uv/)
- Node 22、npm

## 啟動（開發）

```bash
# 1. 後端依賴與合成資料（固定 seed，可重現）
cd backend
uv sync
uv run tactovyn data seed-synthetic

# 2. API（M0 原型需要開啟 POC 端點）
TACTOVYN_ENABLE_POC_API=1 uv run uvicorn app.main:app --port 8000

# 3. 前端
cd ../frontend
npm ci
npm run dev        # http://localhost:5173
```

## 匯入真實 tick 資料

從 Exness 官網下載 Tick History（每月一個 zip），然後：

```bash
cd backend
uv run tactovyn data import exness-eurusd-2025-03 /path/Exness_EURUSD_2025_03.zip \
  --symbol EURUSD --provider Exness --quote-group "<下載頁標示的報價組>" --permission UNVERIFIED
uv run tactovyn data verify exness-eurusd-2025-03
```

資料集不可覆寫；要更新請用新的 id。匯入會拒絕 ask < bid、非正價格、不在 tick 格點上的價格、沒有 UTC 標記的時間，以及時間重疊的來源檔。缺口只會回報，不會補值。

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
