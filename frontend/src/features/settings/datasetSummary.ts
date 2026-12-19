import type { Dataset } from '@/shared/api/client'

/** Everything this computer holds for one instrument from one source, as one line. */
export interface DatasetSummary {
  key: string
  symbol: string
  provider: string
  synthetic: boolean
  /** Stretches of data with nothing missing between them, oldest first. */
  ranges: { firstUtcMs: number; lastUtcMs: number }[]
  /** Stored pieces (normally one per month). */
  parts: number
  tickCount: number
  unexpectedGaps: number
}

/** Two pieces belong to one stretch when only a market closure lies between them: a
 * weekend, or a holiday on top of one. */
const JOIN_WITHIN_MS = 5 * 24 * 60 * 60 * 1000

export function summarizeDatasets(datasets: Dataset[]): DatasetSummary[] {
  const groups = new Map<string, Dataset[]>()
  for (const dataset of datasets) {
    const key = `${dataset.symbol}|${dataset.synthetic ? 'synthetic' : dataset.provider}`
    groups.set(key, [...(groups.get(key) ?? []), dataset])
  }
  const summaries = [...groups.entries()].map(([key, members]): DatasetSummary => {
    const sorted = [...members].sort((a, b) => a.first_tick_utc_ms - b.first_tick_utc_ms)
    const ranges: DatasetSummary['ranges'] = []
    for (const dataset of sorted) {
      const current = ranges.at(-1)
      if (current && dataset.first_tick_utc_ms - current.lastUtcMs <= JOIN_WITHIN_MS) {
        current.lastUtcMs = Math.max(current.lastUtcMs, dataset.last_tick_utc_ms)
      } else {
        ranges.push({ firstUtcMs: dataset.first_tick_utc_ms, lastUtcMs: dataset.last_tick_utc_ms })
      }
    }
    const first = sorted[0] as Dataset
    return {
      key,
      symbol: first.symbol,
      provider: first.provider,
      synthetic: first.synthetic,
      ranges,
      parts: sorted.length,
      tickCount: sorted.reduce((sum, d) => sum + d.tick_count, 0),
      unexpectedGaps: sorted.reduce((sum, d) => sum + d.unexpected_gap_count, 0),
    }
  })
  return summaries.sort((a, b) => a.symbol.localeCompare(b.symbol) || Number(a.synthetic) - Number(b.synthetic))
}
