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
  drawings: (id: string) => getJson<{ drawings: StoredDrawing[] }>(`/api/v1/sessions/${id}/drawings`),
  saveDrawings: (id: string, drawings: StoredDrawing[]) =>
    send<{ drawings: StoredDrawing[] }>('PUT', `/api/v1/sessions/${id}/drawings`, { drawings }),
}
