/** Typed access to the backend. Prices arrive as decimal strings; times as UTC epoch ms. */

export type InstrumentCategory = 'FOREX' | 'METAL' | 'CRYPTO' | 'FUTURES'

/** Inclusive months, `YYYY-MM`. */
export interface MonthSpan {
  first: string
  last: string
}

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
  category: InstrumentCategory
  name: string
  default_sl_pips: string
  /** Months Exness has for the symbol, up to last month; more than one span means a hole. */
  data_spans: MonthSpan[]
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
  /** More bars follow in the direction asked for: newer ones after `after`, otherwise older ones. */
  has_more: boolean
  /** The bar still forming at the replay position; only on a page that ends at it. */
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
  /** What this step made known on the timeframes on screen that the backtest does not store. */
  structure: Record<string, Structure>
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
  /** A close through a level of the structure, outside any setup; `details.kind` says which kind (e.g. `CHOCH`). */
  | 'STRUCTURE_BREAK'
  /** A price zone from the bar that made it known, and the end of it. Both name the zone in full. */
  | 'ORDER_BLOCK'
  | 'ORDER_BLOCK_ENDED'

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

/** An extreme the strategy is following that is not a swing yet: it can still move. */
export interface PendingSwing {
  timeframe: string
  kind: 'HIGH' | 'LOW'
  /** Open time of the bar that made it. */
  time_utc_ms: number
  price: string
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
  /** As of `cursor_utc_ms`; provisional, never part of `events`. Absent in reports uploaded by older versions. */
  pending_swings?: PendingSwing[]
  /** False when this strategy version only marks structure. Absent in older uploaded reports, where every strategy gave signals. */
  gives_signals?: boolean
  /** The timeframes the strategy worked on in this session. Absent or empty in older uploaded reports. */
  timeframes?: string[]
  /** True when `api.structure` gives the strategy's structure on every other timeframe. Absent in older uploaded reports. */
  any_timeframe?: boolean
  /** True when there are more events than asked for: `events` is empty and `api.structure` gives them a stretch at a time. */
  events_left_out?: boolean
  events: StrategyEvent[]
}

/** The strategy's structure on one timeframe: what became known after `from_utc_ms` and by `known_until_utc_ms`. */
export interface Structure {
  timeframe: string
  from_utc_ms: number
  /** The end asked for, or the replay position when that comes first. */
  known_until_utc_ms: number
  events: StrategyEvent[]
  /** As of `known_until_utc_ms`; provisional, never part of `events`. */
  pending_swings: PendingSwing[]
  /** False when there are no bars before `from_utc_ms`. */
  has_older: boolean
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
  /** 2: an anchor and a smaller confirmation timeframe. 1: one timeframe only. */
  timeframe_count: 1 | 2
  /** What the user chooses for this strategy when creating a backtest. */
  options: StrategyOption[]
  /** Closed bars of each timeframe read before the start date. */
  warmup_bars: number
  /** Trading hours of history read before the start at least, whatever the timeframe. Absent in older uploaded reports. */
  warmup_hours_at_least?: number
  /** False when this version only marks structure and never trades. */
  gives_signals: boolean
}

export interface StrategyOption {
  name: string
  label: string
  choices: { value: string; label: string }[]
  default: string
  note: string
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
  /** Absent: Exness months, downloaded first when they are not on this computer. */
  dataset_id?: string | null
  start_date: string
  end_date: string
  strategy_id: string
  strategy_version: string
  /** The strategy's timeframe. A one-timeframe strategy uses only this one. */
  anchor_timeframe: string
  /** For a one-timeframe strategy: the same as `anchor_timeframe`. */
  confirm_timeframe: string
  /** Choices for the strategy's own options; left-out options take their defaults. */
  strategy_params?: Record<string, string> | null
  account: AccountConfig
  execution: ExecutionPolicy
  name?: string
}

export interface DatasetPart {
  dataset_id: string
  content_hash: string
}

export interface SessionConfig extends Omit<SessionRequest, 'name' | 'dataset_id'> {
  dataset_id: string
  /** Null while the session's months are still being downloaded. */
  dataset_content_hash: string | null
  /** Each month the session reads and its fingerprint (monthly data only). */
  dataset_parts?: DatasetPart[] | null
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
  data: SessionData
}

/** Whether a session's market data is all on this computer. */
export interface SessionData {
  state: 'READY' | 'PENDING' | 'FAILED'
  months: number
  months_ready: number
  month: string | null
  phase: 'DOWNLOADING' | 'IMPORTING' | null
  bytes_done: number | null
  bytes_total: number | null
  error: string | null
}

export interface Performance {
  closed: number
  closed_long: number
  closed_short: number
  wins: number
  losses: number
  flat: number
  open_now: number
  open_at_end: number
  net_pnl: string
  return_pct: string
  gross_profit: string
  gross_loss: string
  /** Null fields have no sample or no denominator and are shown as N/A. */
  win_rate_pct: string | null
  profit_factor: string | null
  profit_factor_na: 'NO_TRADES' | 'NO_LOSSES' | null
  average_pnl: string | null
  average_win: string | null
  average_loss: string | null
  largest_win: string | null
  largest_loss: string | null
  r_count: number
  average_r: string | null
  max_consecutive_sl: number
  max_consecutive_losses: number
  exits_sl: number
  exits_tp: number
  exits_manual: number
  average_holding_ms: number | null
  median_holding_ms: number | null
  average_mfe_r: string | null
  average_mae_r: string | null
}

export interface ReportAccount {
  currency: string
  initial_balance: string
  balance: string
  equity: string
  unrealized: string
  max_equity_drawdown: string
  max_equity_drawdown_pct: number
  max_balance_drawdown: string
  max_balance_drawdown_pct: number
}

export interface ReportCounts {
  orders_total: number
  orders_filled: number
  orders_pending: number
  orders_cancelled: number
  orders_expired: number
  signals_total: number
  signals_long: number
  signals_short: number
  signals_ordered: number
  signals_rejected: number
  signals_filled: number
  signals_unfilled: number
}

export interface CurvePoint {
  t: number
  balance: string
  equity: string
}

export interface ReportTrade {
  id: number
  order_id: number
  source: 'MANUAL' | 'AUTO'
  signal_id: string | null
  setup_id: string | null
  side: Side
  state: Trade['state']
  lots: string
  entry_price: string
  entry_ts_ms: number
  sl_price: string
  tp_price: string
  initial_risk: string | null
  exit_price: string | null
  exit_ts_ms: number | null
  exit_reason: Trade['exit_reason']
  pnl: string | null
  pips: string | null
  r_multiple: string | null
  holding_ms: number | null
  mfe_pips: string
  mae_pips: string
  mfe_r: string | null
  mae_r: string | null
  end_price: string | null
  end_unrealized_pnl: string | null
  note: string | null
}

export interface ComparableResult {
  id: string
  name: string
  mode: SessionMode
  closed: number
  net_pnl: string
  return_pct: string
  win_rate_pct: string | null
  max_consecutive_sl: number
  max_equity_drawdown_pct: number
}

export interface Report {
  report_version: string
  session: BacktestSession
  /** A manual backtest still in progress: figures are as of its clock. */
  provisional: boolean
  as_of_utc_ms: number
  account: ReportAccount
  performance: Performance
  counts: ReportCounts
  equity_curve: CurvePoint[]
  trades: ReportTrade[]
  comparable: ComparableResult[]
}

export type RrCohort = 'SIGNALS' | 'TRADES'

export interface RrTarget {
  target: string
  hit: number
  stopped: number
  unresolved: number
  hit_rate_pct: string | null
  stop_rate_pct: string | null
  unresolved_rate_pct: string | null
  resolved: number
  resolved_hit_rate_pct: string | null
  mean_alternative_r: string | null
}

export interface RrSample {
  key: string
  trade_id: number | null
  signal_id: string | null
  side: Side
  entry_ts_ms: number
  entry_price: string
  sl_price: string
  risk_pips: string
  realized_r: string | null
  max_r_before_stop: string | null
  max_r_before_stop_ts_ms: number | null
  max_r_until_end: string | null
  max_r_until_end_ts_ms: number | null
  stopped_ts_ms: number | null
  status: 'STOPPED' | 'OPEN'
}

export interface RrExcluded {
  key: string
  trade_id: number | null
  signal_id: string | null
  side: Side
  at_utc_ms: number
  reason: 'NO_FILL_TICK' | 'NO_VALID_SL' | 'INVALID_INITIAL_RISK'
}

export interface RrStudy {
  analysis_version: string
  session_id: string
  cohort: RrCohort
  provisional: boolean
  start_utc_ms: number
  observed_until_utc_ms: number
  low: string
  high: string
  step: string
  threshold_pct: string
  total: number
  valid: number
  excluded_count: number
  excluded_reasons: Record<string, number>
  unfilled_orders: number
  targets: RrTarget[]
  largest_target_meeting_threshold: string | null
  best_mean_target: string | null
  best_mean_r: string | null
  samples: RrSample[]
  excluded: RrExcluded[]
}

export interface RrGrid {
  low: string
  high: string
  step: string
  threshold: string
}

/** Without a grid the server answers with its own: the default, or the uploaded one. */
export type RrParams = { cohort: RrCohort } & Partial<RrGrid>

export interface SessionResult {
  session_id: string
  closed: number
  net_pnl: string
  return_pct: string
}

export interface DataMonth {
  symbol: string
  /** YYYY-MM */
  month: string
}

export interface DataActivity extends DataMonth {
  phase: 'DOWNLOADING' | 'IMPORTING'
  bytes_done: number
  /** Null when Exness does not state the size of the file. */
  bytes_total: number | null
}

export interface DataDownloadStatus {
  /** False on the cloud report service, which holds no market data. */
  available: boolean
  downloading: DataActivity | null
  importing: DataActivity | null
  /** Months still to fetch, in order; the ones in progress included. */
  queued: DataMonth[]
  failed: (DataMonth & { error: string })[]
  /** Months that arrived since the program started, most recent last. */
  finished: DataMonth[]
  /** Months the last request added. */
  added: DataMonth[]
}

export interface AppUser {
  username: string
  role: 'LOCAL' | 'INVESTOR' | 'ADMIN'
}

/** Which product this page is: the desktop program, or the cloud report service. */
export interface AppInfo {
  mode: 'desktop' | 'cloud'
  version: string
  /** Null on the cloud service until someone signs in. */
  user: AppUser | null
}

/** Desktop: where the program's own update stands. */
export interface UpdateStatus {
  /** OFF: this copy does not update itself. MANUAL: a newer version exists but must be installed by hand. */
  state: 'OFF' | 'IDLE' | 'CHECKING' | 'CURRENT' | 'DOWNLOADING' | 'READY' | 'MANUAL' | 'FAILED'
  current: string
  latest: string | null
  /** Downloaded share, 0 to 1. */
  progress: number | null
  message: string | null
  page_url: string | null
  /** True on the first start after an update was installed. */
  just_updated: boolean
}

/** Cloud: what the list shows for an uploaded backtest. */
export interface CloudReportSummary {
  name: string
  mode: 'MANUAL' | 'AUTO'
  symbol: string
  start_date: string
  end_date: string
  strategy_id: string
  strategy_version: string
  strategy_status: string
  anchor_timeframe: string
  confirm_timeframe: string
  provisional: boolean
  as_of_utc_ms: number
  currency: string
  net_pnl: string
  return_pct: string
  closed: number
  win_rate_pct: string | null
  max_equity_drawdown_pct: number
  dataset_label: string
  synthetic: boolean
}

export interface CloudReport {
  id: string
  owner: string
  uploaded_at_utc_ms: number
  uploads: number
  package_hash: string
  summary: CloudReportSummary
}

/** Cloud: what a report's header needs besides the report itself. */
export interface CloudReportContext {
  dataset: Dataset | null
  strategies: Strategy[]
  owner: string
  uploaded_at_utc_ms: number
  package_hash: string
  app_version: string
}

/** Desktop: the cloud service this program uploads to. */
export interface CloudLink {
  linked: boolean
  url: string | null
  username: string | null
  linked_at_utc_ms: number | null
}

/** Desktop: the last upload of a backtest. */
export interface CloudUpload {
  session_id: string
  uploaded_at_utc_ms: number
  username: string
  url: string
  cloud_report_id: string
  /** False when the backtest changed after it was uploaded. */
  current: boolean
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

let onSignedOut: (() => void) | null = null

/** Called when the cloud service answers that nobody is signed in (the sign-in ended). */
export function setSignedOutHandler(handler: () => void): void {
  onSignedOut = handler
}

async function send<T>(method: string, url: string, body?: unknown): Promise<T> {
  let response: Response
  try {
    response = await fetch(url, {
      method,
      headers: {
        Accept: 'application/json',
        // The cloud service only accepts changes that carry this header: a page on another
        // site cannot add it, so it cannot act with a signed-in visitor's cookie.
        'X-Tactovyn-Request': '1',
        ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0, '無法連線到伺服器，請檢查網路後重試。')
  }
  if (!response.ok) {
    // Application errors carry { code, message }; anything else gets a generic message.
    const payload = (await response.json().catch(() => null)) as { code?: string; message?: string } | null
    if (response.status === 401 && payload?.code === 'UNAUTHORIZED') onSignedOut?.()
    throw new ApiError(
      response.status,
      payload?.message ?? `伺服器回應錯誤（${response.status}）。`,
      payload?.code ?? null,
    )
  }
  if (response.status === 204) return undefined as T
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
  appInfo: () => getJson<AppInfo>('/api/v1/app'),
  update: () => getJson<UpdateStatus>('/api/v1/update'),
  checkUpdate: () => send<UpdateStatus>('POST', '/api/v1/update/check'),
  restartToUpdate: () => send<UpdateStatus>('POST', '/api/v1/update/restart'),
  signIn: (username: string, password: string) => send<AppUser>('POST', '/api/v1/auth/login', { username, password }),
  signOut: () => send<void>('POST', '/api/v1/auth/logout'),
  changePassword: (currentPassword: string, newPassword: string) =>
    send<void>('POST', '/api/v1/auth/password', { current_password: currentPassword, new_password: newPassword }),
  cloudReports: () => getJson<CloudReport[]>('/api/v1/cloud/reports'),
  cloudReportContext: (id: string) => getJson<CloudReportContext>(`/api/v1/cloud/reports/${id}/context`),
  deleteCloudReport: (id: string) => send<void>('DELETE', `/api/v1/cloud/reports/${id}`),
  cloudLink: () => getJson<CloudLink>('/api/v1/cloud/link'),
  linkCloud: (url: string, username: string, password: string) =>
    send<CloudLink>('PUT', '/api/v1/cloud/link', { url, username, password }),
  unlinkCloud: () => send<CloudLink>('DELETE', '/api/v1/cloud/link'),
  cloudUploads: () => getJson<CloudUpload[]>('/api/v1/cloud/uploads'),
  uploadSession: (id: string) => send<CloudUpload>('POST', `/api/v1/sessions/${id}/upload`),
  instruments: () => getJson<Instrument[]>('/api/v1/instruments'),
  datasets: () => getJson<Dataset[]>('/api/v1/datasets'),
  strategies: () => getJson<Strategy[]>('/api/v1/strategies'),
  sessions: () => getJson<BacktestSession[]>('/api/v1/sessions'),
  session: (id: string) => getJson<BacktestSession>(`/api/v1/sessions/${id}`),
  /** `commandId` makes the create safe to resend: the same id returns the same session. */
  createSession: (commandId: string, request: SessionRequest) =>
    send<BacktestSession>('POST', '/api/v1/sessions', { command_id: commandId, request }),
  /** Removes the backtest and everything recorded for it on this computer. */
  deleteSession: (id: string) => send<void>('DELETE', `/api/v1/sessions/${id}`),
  /** The newest bars, or the ones just before or just after a moment. */
  sessionBars: (id: string, timeframe: string, at: { before?: number; after?: number }, limit = 800) =>
    getJson<BarsPage>(`/api/v1/sessions/${id}/bars`, { timeframe, ...at, limit }),
  advance: (id: string, request: AdvanceRequest) =>
    send<AdvanceResult>('POST', `/api/v1/sessions/${id}/advance`, request),
  trading: (id: string) => getJson<TradingResponse>(`/api/v1/sessions/${id}/trading`),
  retrySessionData: (id: string) => send<BacktestSession>('POST', `/api/v1/sessions/${id}/data/retry`),
  job: (id: string) => getJson<JobResponse>(`/api/v1/sessions/${id}/job`),
  runSession: (id: string) => send<JobResponse>('POST', `/api/v1/sessions/${id}/run`),
  cancelJob: (id: string) => send<JobResponse>('POST', `/api/v1/sessions/${id}/job/cancel`),
  intents: (id: string) => getJson<SignalIntent[]>(`/api/v1/sessions/${id}/intents`),
  strategyState: (id: string, maxEvents?: number) => getJson<StrategyState>(`/api/v1/sessions/${id}/strategy`, { max_events: maxEvents }),
  structure: (id: string, timeframe: string, after: number, by: number) =>
    getJson<Structure>(`/api/v1/sessions/${id}/structure`, { timeframe, after, by }),
  previewOrder: (id: string, draft: OrderDraft) =>
    send<PreviewResponse>('POST', `/api/v1/sessions/${id}/orders/preview`, draft),
  submitOrder: (id: string, command: CommandEnvelope, order: OrderDraft) =>
    send<TradingResponse>('POST', `/api/v1/sessions/${id}/orders`, { ...command, order }),
  cancelOrder: (id: string, orderId: number, command: CommandEnvelope) =>
    send<TradingResponse>('POST', `/api/v1/sessions/${id}/orders/${orderId}/cancel`, command),
  closeTrade: (id: string, tradeId: number, command: CommandEnvelope) =>
    send<TradingResponse>('POST', `/api/v1/sessions/${id}/trades/${tradeId}/close`, command),
  dataDownload: () => getJson<DataDownloadStatus>('/api/v1/data/download'),
  startDataDownload: (symbol: string, firstMonth: string, lastMonth: string) =>
    send<DataDownloadStatus>('POST', '/api/v1/data/download', { symbol, first_month: firstMonth, last_month: lastMonth }),
  report: (id: string) => getJson<Report>(`/api/v1/sessions/${id}/report`),
  rr: (id: string, params: RrParams) => getJson<RrStudy>(`/api/v1/sessions/${id}/rr`, { ...params }),
  sessionResults: () => getJson<SessionResult[]>('/api/v1/session-results'),
  setTradeNote: (id: string, tradeId: number, note: string) =>
    send<{ id: number; note: string | null }>('PUT', `/api/v1/sessions/${id}/trades/${tradeId}/note`, { note }),
  tradesCsvUrl: (id: string) => `/api/v1/sessions/${id}/report/trades.csv`,
  rrCsvUrl: (id: string, params: RrParams) =>
    `/api/v1/sessions/${id}/rr.csv?${new URLSearchParams(Object.entries(params).filter(([, value]) => value !== undefined))}`,
  drawings: (id: string) => getJson<{ drawings: StoredDrawing[] }>(`/api/v1/sessions/${id}/drawings`),
  saveDrawings: (id: string, drawings: StoredDrawing[]) =>
    send<{ drawings: StoredDrawing[] }>('PUT', `/api/v1/sessions/${id}/drawings`, { drawings }),
}
