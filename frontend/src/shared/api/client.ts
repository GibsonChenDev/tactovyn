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
}

export class ApiError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function getJson<T>(path: string, params?: Record<string, string | number | undefined>): Promise<T> {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value !== undefined) query.set(key, String(value))
  }
  const url = query.size ? `${path}?${query}` : path
  let response: Response
  try {
    response = await fetch(url, { headers: { Accept: 'application/json' } })
  } catch {
    throw new ApiError(0, '無法連線到伺服器，請檢查網路後重試。')
  }
  if (!response.ok) {
    throw new ApiError(response.status, `伺服器回應錯誤（${response.status}）。`)
  }
  return (await response.json()) as T
}

export const api = {
  instruments: () => getJson<Instrument[]>('/api/v1/instruments'),
  datasets: () => getJson<Dataset[]>('/api/v1/datasets'),
  /** M0 prototype endpoint; replaced by session-scoped bars in M1/M2. */
  pocBars: (datasetId: string, timeframe: string, before?: number, limit = 800) =>
    getJson<BarsPage>('/api/v1/poc/bars', { dataset_id: datasetId, timeframe, before, limit }),
}
