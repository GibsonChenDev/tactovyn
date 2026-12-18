import { LineChart } from 'echarts/charts'
import { AxisPointerComponent, GridComponent, TooltipComponent } from 'echarts/components'
import * as echarts from 'echarts/core'
import type { EChartsCoreOption } from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { useEffect, useRef } from 'react'
import { useTheme } from '@/shared/theme/theme'

echarts.use([LineChart, GridComponent, TooltipComponent, AxisPointerComponent, CanvasRenderer])

export interface ChartColors {
  text: string
  muted: string
  faint: string
  border: string
  surface: string
  elevated: string
  accent: string
  profit: string
  loss: string
}

function readColors(): ChartColors {
  const style = getComputedStyle(document.documentElement)
  const token = (name: string) => style.getPropertyValue(name).trim()
  return {
    text: token('--text'),
    muted: token('--text-muted'),
    faint: token('--text-faint'),
    border: token('--border'),
    surface: token('--surface'),
    elevated: token('--elevated'),
    accent: token('--accent'),
    profit: token('--profit'),
    loss: token('--loss'),
  }
}

interface EChartProps {
  /** Builds the chart from the design tokens of the current theme. */
  option: (colors: ChartColors) => EChartsCoreOption
  /** Charts in the same group share one crosshair. */
  group?: string
  height: number
  label: string
  testId?: string
}

/** A report chart. It follows the theme and its container's width. */
export function EChart({ option, group, height, label, testId }: EChartProps) {
  const element = useRef<HTMLDivElement>(null)
  const chart = useRef<echarts.ECharts | null>(null)
  const theme = useTheme((s) => s.theme)

  useEffect(() => {
    if (!element.current) return
    const instance = echarts.init(element.current)
    chart.current = instance
    if (group) {
      instance.group = group
      echarts.connect(group)
    }
    const observer = new ResizeObserver(() => instance.resize())
    observer.observe(element.current)
    return () => {
      observer.disconnect()
      instance.dispose()
      chart.current = null
    }
  }, [group])

  useEffect(() => {
    chart.current?.setOption(option(readColors()), true)
  }, [option, theme])

  return <div ref={element} role="img" aria-label={label} style={{ height }} data-testid={testId} />
}
