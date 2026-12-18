import type { EChartsCoreOption } from 'echarts/core'
import { useCallback, useMemo } from 'react'
import { formatMoney } from '@/features/trading/format'
import type { CurvePoint } from '@/shared/api/client'
import { formatDate, formatDateTime } from '@/shared/lib/time'
import { EChart, type ChartColors } from './EChart'
import { drawdownSeries } from './reportView'

const GROUP = 'report-equity'
const GRID = { left: 64, right: 16 }

function base(colors: ChartColors, endMs: number, startMs: number): EChartsCoreOption {
  return {
    animation: false,
    textStyle: { fontFamily: 'inherit' },
    xAxis: {
      type: 'time',
      min: startMs,
      max: endMs,
      axisLine: { lineStyle: { color: colors.border } },
      axisTick: { show: false },
      axisLabel: { color: colors.faint, fontSize: 11, hideOverlap: true, formatter: (value: number) => formatDate(value).slice(5) },
      splitLine: { show: false },
      axisPointer: { label: { show: false }, lineStyle: { color: colors.faint, type: 'dashed' } },
    },
    tooltip: {
      trigger: 'axis',
      backgroundColor: colors.elevated,
      borderColor: colors.border,
      padding: [6, 10],
      textStyle: { color: colors.text, fontSize: 12 },
      extraCssText: 'box-shadow: var(--shadow-pop); font-variant-numeric: tabular-nums;',
    },
  }
}

interface Hover {
  axisValue: number
  seriesName: string
  value: [number, number]
  color: string
}

const row = (color: string, name: string, value: string) =>
  `<div style="display:flex;align-items:center;gap:8px;justify-content:space-between;min-width:170px">` +
  `<span><span style="display:inline-block;width:10px;height:2px;background:${color};vertical-align:middle;margin-right:6px"></span>${name}</span>` +
  `<b style="font-weight:600">${value}</b></div>`

interface EquityChartsProps {
  curve: CurvePoint[]
  startMs: number
  endMs: number
  currency: string
}

/** Equity and balance on one scale, with the drawdown of equity in its own chart below.
 *  The two share a time axis and a crosshair. */
export function EquityCharts({ curve, startMs, endMs, currency }: EquityChartsProps) {
  const drawdown = useMemo(() => drawdownSeries(curve), [curve])

  const equityOption = useCallback(
    (colors: ChartColors): EChartsCoreOption => ({
      ...base(colors, endMs, startMs),
      grid: { ...GRID, top: 12, bottom: 24 },
      yAxis: {
        type: 'value',
        scale: true,
        axisLabel: { color: colors.faint, fontSize: 11, formatter: (value: number) => value.toLocaleString('en-US') },
        splitLine: { lineStyle: { color: colors.border, opacity: 0.6 } },
      },
      tooltip: {
        ...(base(colors, endMs, startMs).tooltip as object),
        formatter: (items: Hover[]) =>
          `<div style="color:${colors.muted};margin-bottom:4px">${formatDateTime(items[0]?.axisValue ?? 0)}</div>` +
          items.map((item) => row(item.color, item.seriesName, `${formatMoney(String(item.value[1]))} ${currency}`)).join(''),
      },
      series: [
        {
          name: '淨值',
          type: 'line',
          showSymbol: false,
          lineStyle: { width: 2, color: colors.accent },
          itemStyle: { color: colors.accent },
          data: curve.map((p) => [p.t, Number(p.equity)]),
        },
        {
          name: '餘額',
          type: 'line',
          step: 'end',
          showSymbol: false,
          lineStyle: { width: 1.5, color: colors.muted },
          itemStyle: { color: colors.muted },
          data: curve.map((p) => [p.t, Number(p.balance)]),
        },
      ],
    }),
    [curve, currency, endMs, startMs],
  )

  const drawdownOption = useCallback(
    (colors: ChartColors): EChartsCoreOption => ({
      ...base(colors, endMs, startMs),
      grid: { ...GRID, top: 8, bottom: 24 },
      yAxis: {
        type: 'value',
        max: 0,
        splitNumber: 2,
        axisLabel: { color: colors.faint, fontSize: 11, formatter: (value: number) => `${value}%` },
        splitLine: { lineStyle: { color: colors.border, opacity: 0.6 } },
      },
      tooltip: {
        ...(base(colors, endMs, startMs).tooltip as object),
        formatter: (items: Hover[]) =>
          `<div style="color:${colors.muted};margin-bottom:4px">${formatDateTime(items[0]?.axisValue ?? 0)}</div>` +
          row(colors.loss, '淨值回撤', `${(items[0]?.value[1] ?? 0).toFixed(2)}%`),
      },
      series: [
        {
          name: '淨值回撤',
          type: 'line',
          showSymbol: false,
          lineStyle: { width: 1.5, color: colors.loss },
          itemStyle: { color: colors.loss },
          areaStyle: { color: colors.loss, opacity: 0.14 },
          data: drawdown.map((p) => [p.t, Number(p.pct.toFixed(4))]),
        },
      ],
    }),
    [drawdown, endMs, startMs],
  )

  return (
    <div>
      <EChart option={equityOption} group={GROUP} height={260} label="淨值與餘額曲線" testId="equity-chart" />
      <p className="mt-3 mb-1 pl-1 text-xs text-muted">淨值回撤（自前高回落的比例，含未實現損益）</p>
      <EChart option={drawdownOption} group={GROUP} height={120} label="淨值回撤曲線" testId="drawdown-chart" />
    </div>
  )
}
