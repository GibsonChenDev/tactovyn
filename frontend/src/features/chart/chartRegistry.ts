import type { Chart } from 'klinecharts'
import type { ChartId } from './drawings'

/** Live chart instances, for cross-chart crosshair sync and view commands. */
export const charts = new Map<ChartId, Chart>()

/** Scroll a chart back to its most recent bar. */
export function resetChartView(chartId: ChartId): void {
  charts.get(chartId)?.scrollToRealTime(160)
}
