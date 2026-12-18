/** Typed access to the backend. Prices arrive as decimal strings; times as UTC epoch ms. */

export interface Instrument {
  symbol: string
  spec_version: string
  verified: boolean
  contract_size: string
  pip_size: string
  tick_size: string
  price_digits: number
  volume_min: string
  volume_step: string
  volume_max: string
  quote_currency: string
}

export interface DatasetGap {
  start_utc_ms: number
  end_utc_ms: number
  minutes: number
  kind: 'weekend' | 'daily_break' | 'unexpected'
}

export interface Dataset {
  id: string
  label: string
  symbol: string
  provider: string
  quote_group: string
  synthetic: boolean
  permission_status: string
  first_tick_utc_ms: number
  last_tick_utc_ms: number
  bar_calendar: string
  tick_count: number
  unexpected_gap_count: number
  gaps: DatasetGap[]
  content_hash: string
  notes: string[]
}

export interface Bar {
  open_utc_ms: number
  close_utc_ms: number
  open: string
  high: string
  low: string
  close: string
  tick_count: number
  status: string
}

export interface BarsPage {
  dataset_id: string
  timeframe: string
  bars: Bar[]
  has_more: boolean
  /** The bar still forming at the replay position; only on the latest page. */
  partial: Bar | null
  /** Replay position the page was read at. */
  cursor_utc_ms: number
}

export interface AdvanceRequest {
  command_id: string
  expected_revision: number
  /** The step is measured in bars of this timeframe. */
  unit: string
  count: number
  /** Timeframes on screen; the result carries what became visible on each. */
  timeframes: string[]
}

export interface AdvanceResult {
  session: BacktestSession
  from_cursor_utc_ms: number
  to_cursor_utc_ms: number
  bars: Record<string, { closed: Bar[]; partial: Bar | null }>
  /** True when the command had already been applied and nothing moved now. */
  replayed: boolean
  /** The account as of the new position. */
  trading: Trading
  /** The strategy at the new position; `events` holds only what this step made known. */
  strategy: StrategyState
}

export type Side = 'BUY' | 'SELL'
export type OrderType = 'MARKET' | 'LIMIT'

export interface Quote {
  ts_utc_ms: number
  bid: string
  ask: string
  spread_pips: string
}

export interface Account {
  currency: string
  balance: string
  equity: string
  used_margin: string
  free_margin: string
  /** Planned loss if every open trade hit its stop. */
  open_risk: string
  open_risk_pct: string | null
  risk_pct: string
  risk_budget: string
  leverage: number
  max_equity_drawdown: string
  max_equity_drawdown_pct: number
  max_balance_drawdown: string
  max_balance_drawdown_pct: number
  new_exposure_blocked: boolean
}

export interface Order {
  id: number
  side: Side
  type: OrderType
  state: 'PENDING' | 'FILLED' | 'CANCELLED' | 'REJECTED' | 'EXPIRED_AT_END'
  reason: string | null
  lots: string
  limit_price: string | null
  sl_price: string
  tp_price: string
  expected_entry_price: string
  ref_bid: string
  ref_ask: string
  planned_risk: string
  submitted_at_ms: number
  resolved_at_ms: number | null
  trade_id: number | null
  source: 'MANUAL' | 'AUTO'
  signal_id: string | null
}

export interface Trade {
  id: number
  order_id: number
  side: Side
  state: 'OPEN' | 'CLOSED' | 'OPEN_AT_BACKTEST_END'
  lots: string
  entry_price: string
  entry_ts_ms: number
  sl_price: string
  tp_price: string
  margin: string
  initial_risk: string | null
  close_requested: boolean
  exit_price: string | null
  exit_ts_ms: number | null
  exit_reason: 'SL' | 'TP' | 'MANUAL' | null
  pnl: string | null
  pips: string | null
  r_multiple: string | null
  unrealized_pnl: string | null
  end_price: string | null
  end_unrealized_pnl: string | null
}

export interface Trading {
  /** The last quote before the replay position; null before the first tick of the data. */
  quote: Quote | null
  account: Account
  /** Newest first. */
  orders: Order[]
  trades: Trade[]
}

export type StrategyEventType =
  | 'SWING_CONFIRMED'
  | 'ANCHOR_SETUP'
  | 'ANCHOR_OTHER_LEVEL_BREAK'
  | 'CHOCH_CONFIRMED'
  | 'SIGNAL_READY'
  | 'SETUP_EXPIRED'
  | 'SETUP_SUPERSEDED'

export interface StrategySwing {
  kind: 'HIGH' | 'LOW'
  /** Open time of the pivot bar. */
  time_utc_ms: number
  price: string
  confirmed_at_utc_ms: number
}

export interface StrategyEvent {
  id: string
  type: StrategyEventType
  timeframe: string
  event_time_utc_ms: number
  /** When it became known; never after the session's clock. */
  detected_at_utc_ms: number
  setup_id: string | null
  direction: 'LONG' | 'SHORT' | null
  reason_code: string
  swings: Record<string, StrategySwing>
  levels: Record<string, string>
  details: Record<string, unknown>
}

export interface WaitingSetup {
  setup_id: string
  direction: 'LONG' | 'SHORT'
  created_at_utc_ms: number
  level: string
  anchor_bars_waited: number
  anchor_bars_left: number
}

export interface StrategyState {
  strategy_id: string
  strategy_version: string
  strategy_status: string
  anchor_timeframe: string
  confirm_timeframe: string
  cursor_utc_ms: number
  warming_up: boolean
  waiting_setups: WaitingSetup[]
  events: StrategyEvent[]
}

export type JobState = 'QUEUED' | 'RUNNING' | 'COMPLETED' | 'CANCELLED' | 'FAILED'

export interface AutoJob {
  state: JobState
  attempt: number
  /** Replay time the run has reached. */
  progress_utc_ms: number
  start_utc_ms: number
  end_exclusive_utc_ms: number
  /** Share of the period covered, 0–100, as measured by the run. */
  progress_pct: number
  cancel_requested: boolean
  error_code: string | null
  error_message: string | null
  queued_at: string
  started_at: string | null
  finished_at: string | null
}

export interface JobResponse {
  session: BacktestSession
  /** Null when the session has never been run. */
  job: AutoJob | null
}

/** What the execution policy did with one signal of an automatic backtest. */
export interface SignalIntent {
  signal_id: string
  at_utc_ms: number
  side: 'BUY' | 'SELL'
  outcome: 'ORDER' | 'REJECTED'
  order_id: number | null
  reason_code: string | null
  reason_message: string | null
}

export interface TradingResponse {
  session: BacktestSession
  trading: Trading
  replayed: boolean
}

export interface OrderDraft {
  side: Side
  type: OrderType
  limit_price: string | null
  sl_price: string
  tp_price: string
  /** Null uses the largest size the risk budget allows. */
  lots: string | null
}

export interface OrderPreview {
  expected_entry_price: string
  stop_pips: string
  target_pips: string
  reward_to_risk: string
  risk_budget: string
  max_lots: string
  lots: string
  planned_risk: string
  planned_reward: string
  margin: string
  free_margin: string
  free_margin_after: string
  open_risk_after: string
  open_risk_after_pct: string | null
}

export interface PreviewResponse {
  quote: Quote | null
  preview: OrderPreview | null
  rejection: { code: string; message: string } | null
}

/** A command the server applies at most once per `command_id`. */
export interface CommandEnvelope {
  command_id: string
  expected_revision: number
}

export interface Strategy {
  id: string
  version: string
  display_name: string
  status: 'PROVISIONAL' | 'APPROVED'
  summary: string
  rules_ref: string
  /** The client's own words, verbatim. */
  original_text: string[]
  rules: { title: string; items: string[] }[]
  parameters: { name: string; value: string; note: string }[]
  /** False until signal detection for this version is implemented. */
  engine_ready: boolean
}

export type SessionMode = 'MANUAL' | 'AUTO'
export type StopLossMode = 'FIXED_PIPS' | 'STRUCTURE'

export interface AccountConfig {
  initial_balance: string
  risk_pct: string
  leverage: number
}

export interface ExecutionPolicy {
  sl_mode: StopLossMode
  sl_pips: string | null
  sl_buffer_pips: string
  tp_rr: string
}

export interface SessionRequest {
  mode: SessionMode
  symbol: string
  dataset_id: string
  start_date: string
  end_date: string
  strategy_id: string
  strategy_version: string
  anchor_timeframe: string
  confirm_timeframe: string
  account: AccountConfig
  execution: ExecutionPolicy
  name?: string
}

export interface SessionConfig extends Omit<SessionRequest, 'name'> {
  dataset_content_hash: string
  instrument_spec_version: string
  bar_calendar: string
  display_time_zone: string
  start_utc_ms: number
  end_exclusive_utc_ms: number
  strategy_status: 'PROVISIONAL' | 'APPROVED'
}

export interface SessionNotice {
  code: string
  detail: Record<string, unknown>
}

export interface BacktestSession {
  id: string
  name: string
  mode: SessionMode
  symbol: string
  dataset_id: string
  state: string
  cursor_utc_ms: number
  revision: number
  config: SessionConfig
  config_hash: string
  created_at: string
  updated_at: string
  notices: SessionNotice[]
}

export interface StoredDrawing {
  id: string
  symbol: string
  chartId: 'anchor' | 'confirm'
  overlay: string
  points: { timestamp: number; value: number }[]
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string | null
  constructor(status: number, message: string, code: string | null = null) {
    super(message)
    this.status = status
    this.code = code
  }
}

async function send<T>(method: string, url: string, body?: unknown): Promise<T> {
  let response: Response
  try {
    response = await fetch(url, {
      method,
      headers: { Accept: 'application/json', ...(body === undefined ? {} : { 'Content-Type': 'application/json' }) },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0, '無法連線到伺服器，請檢查網路後重試。')
  }
  if (!response.ok) {
    // Application errors carry { code, message }; anything else gets a generic message.
    const payload = (await response.json().catch(() => null)) as { code?: string; message?: string } | null
    throw new ApiError(
      response.status,
      payload?.message ?? `伺服器回應錯誤（${response.status}）。`,
      payload?.code ?? null,
    )
  }
  return (await response.json()) as T
}

function getJson<T>(path: string, params?: Record<string, string | number | undefined>): Promise<T> {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value !== undefined) query.set(key, String(value))
  }
  return send<T>('GET', query.size ? `${path}?${query}` : path)
}

export const api = {
  instruments: () => getJson<Instrument[]>('/api/v1/instruments'),
  datasets: () => getJson<Dataset[]>('/api/v1/datasets'),
  strategies: () => getJson<Strategy[]>('/api/v1/strategies'),
  sessions: () => getJson<BacktestSession[]>('/api/v1/sessions'),
  session: (id: string) => getJson<BacktestSession>(`/api/v1/sessions/${id}`),
  /** `commandId` makes the create safe to resend: the same id returns the same session. */
  createSession: (commandId: string, request: SessionRequest) =>
    send<BacktestSession>('POST', '/api/v1/sessions', { command_id: commandId, request }),
  sessionBars: (id: string, timeframe: string, before?: number, limit = 800) =>
    getJson<BarsPage>(`/api/v1/sessions/${id}/bars`, { timeframe, before, limit }),
  advance: (id: string, request: AdvanceRequest) =>
    send<AdvanceResult>('POST', `/api/v1/sessions/${id}/advance`, request),
  trading: (id: string) => getJson<TradingResponse>(`/api/v1/sessions/${id}/trading`),
  job: (id: string) => getJson<JobResponse>(`/api/v1/sessions/${id}/job`),
  runSession: (id: string) => send<JobResponse>('POST', `/api/v1/sessions/${id}/run`),
  cancelJob: (id: string) => send<JobResponse>('POST', `/api/v1/sessions/${id}/job/cancel`),
  intents: (id: string) => getJson<SignalIntent[]>(`/api/v1/sessions/${id}/intents`),
  strategyState: (id: string) => getJson<StrategyState>(`/api/v1/sessions/${id}/strategy`),
  previewOrder: (id: string, draft: OrderDraft) =>
    send<PreviewResponse>('POST', `/api/v1/sessions/${id}/orders/preview`, draft),
  submitOrder: (id: string, command: CommandEnvelope, order: OrderDraft) =>
    send<TradingResponse>('POST', `/api/v1/sessions/${id}/orders`, { ...command, order }),
  cancelOrder: (id: string, orderId: number, command: CommandEnvelope) =>
    send<TradingResponse>('POST', `/api/v1/sessions/${id}/orders/${orderId}/cancel`, command),
  closeTrade: (id: string, tradeId: number, command: CommandEnvelope) =>
    send<TradingResponse>('POST', `/api/v1/sessions/${id}/trades/${tradeId}/close`, command),
  drawings: (id: string) => getJson<{ drawings: StoredDrawing[] }>(`/api/v1/sessions/${id}/drawings`),
  saveDrawings: (id: string, drawings: StoredDrawing[]) =>
    send<{ drawings: StoredDrawing[] }>('PUT', `/api/v1/sessions/${id}/drawings`, { drawings }),
}
