import type { Chart } from 'klinecharts'
import type { ChartId } from './drawings'

/** Live chart instances, for cross-chart crosshair sync and view commands. */
export const charts = new Map<ChartId, Chart>()

/** Scroll a chart back to its most recent bar. */
export function resetChartView(chartId: ChartId): void {
  charts.get(chartId)?.scrollToRealTime(160)
}

const PERIOD_MS = { second: 1000, minute: 60_000, hour: 3_600_000, day: 86_400_000, week: 604_800_000 } as const
/** Bars kept to the right of a located moment, so what follows it is visible too. */
const BARS_AFTER = 14

/** Bring a moment of history into view on every chart, with some of what came after it. */
export function scrollChartsTo(utcMs: number): void {
  for (const chart of charts.values()) {
    const period = chart.getPeriod()
    const unit = period ? PERIOD_MS[period.type as keyof typeof PERIOD_MS] : undefined
    const barMs = period && unit ? period.span * unit : 0
    chart.scrollToTimestamp(utcMs + BARS_AFTER * barMs, 200)
  }
}

// Development builds expose the chart instances so end-to-end tests can compare what is
// drawn with what the API serves. Production builds do not include this.
if (import.meta.env.DEV) {
  ;(window as unknown as { __tactovynCharts?: typeof charts }).__tactovynCharts = charts
}
