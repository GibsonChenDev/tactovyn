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

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

/** Like `scrollChartsTo`, for a moment that may be older than the bars loaded so far:
 *  keeps scrolling back, which makes each chart load older pages, until the moment is
 *  on every chart or nothing older arrives. */
export async function locateOnCharts(utcMs: number, isCurrent: () => boolean = () => true): Promise<void> {
  for (let attempt = 0; attempt < 40 && isCurrent(); attempt++) {
    const firsts = [...charts.values()].map((chart) => chart.getDataList()[0]?.timestamp)
    const ready = firsts.length > 0 && firsts.every((first) => first !== undefined)
    if (ready && firsts.every((first) => (first as number) <= utcMs)) {
      scrollChartsTo(utcMs)
      return
    }
    if (ready) {
      for (const chart of charts.values()) {
        const first = chart.getDataList()[0]?.timestamp
        if (first !== undefined && first > utcMs) chart.scrollToTimestamp(first, 0)
      }
    }
    await wait(250)
  }
  if (isCurrent()) scrollChartsTo(utcMs)
}

// Development builds expose the chart instances so end-to-end tests can compare what is
// drawn with what the API serves. Production builds do not include this.
if (import.meta.env.DEV) {
  ;(window as unknown as { __tactovynCharts?: typeof charts }).__tactovynCharts = charts
}
