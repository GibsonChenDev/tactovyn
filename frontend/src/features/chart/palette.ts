import type { DeepPartial, Styles } from 'klinecharts'
import { token, withAlpha } from '@/shared/theme/theme'

/** Concrete colours for canvas drawing, resolved from the design tokens of the active theme. */
export interface ChartPalette {
  bg: string
  surface: string
  elevated: string
  border: string
  text: string
  muted: string
  faint: string
  accent: string
  profit: string
  loss: string
  warning: string
  london: string
  newyork: string
  /** Session shading opacity; light backgrounds need less to stay subtle. */
  sessionFillAlpha: number
}

export const FONT_FAMILY =
  "'Inter Variable', Inter, 'PingFang TC', 'Microsoft JhengHei', 'Noto Sans TC', system-ui, sans-serif"

let current: ChartPalette | null = null

export function refreshPalette(): ChartPalette {
  current = {
    bg: token('--bg'),
    surface: token('--surface'),
    elevated: token('--elevated'),
    border: token('--border'),
    text: token('--text'),
    muted: token('--text-muted'),
    faint: token('--text-faint'),
    accent: token('--accent'),
    profit: token('--profit'),
    loss: token('--loss'),
    warning: token('--warning'),
    london: token('--london'),
    newyork: token('--newyork'),
    sessionFillAlpha: document.documentElement.dataset.theme === 'light' ? 0.04 : 0.07,
  }
  return current
}

export function palette(): ChartPalette {
  return current ?? refreshPalette()
}

export function chartStyles(p: ChartPalette): DeepPartial<Styles> {
  const axisText = { color: p.muted, size: 11, family: FONT_FAMILY }
  const crosshairText = {
    color: p.bg,
    backgroundColor: p.text,
    borderColor: p.text,
    size: 11,
    family: FONT_FAMILY,
    borderRadius: 3,
  }
  const crosshairLine = { color: p.faint, dashedValue: [3, 3] }
  return {
    grid: {
      horizontal: { color: withAlpha(p.border, 0.55), dashedValue: [2, 4] },
      vertical: { color: withAlpha(p.border, 0.35), dashedValue: [2, 4] },
    },
    candle: {
      bar: {
        upColor: p.profit,
        downColor: p.loss,
        noChangeColor: p.muted,
        upBorderColor: p.profit,
        downBorderColor: p.loss,
        noChangeBorderColor: p.muted,
        upWickColor: p.profit,
        downWickColor: p.loss,
        noChangeWickColor: p.muted,
      },
      priceMark: {
        high: { color: p.muted, textFamily: FONT_FAMILY },
        low: { color: p.muted, textFamily: FONT_FAMILY },
        last: {
          upColor: p.profit,
          downColor: p.loss,
          noChangeColor: p.muted,
          text: { family: FONT_FAMILY, size: 11, color: p.bg },
        },
      },
      tooltip: {
        showRule: 'always',
        title: { show: false },
        legend: {
          color: p.muted,
          size: 11,
          family: FONT_FAMILY,
          template: [
            { title: 'O ', value: '{open}' },
            { title: 'H ', value: '{high}' },
            { title: 'L ', value: '{low}' },
            { title: 'C ', value: '{close}' },
          ],
        },
      },
    },
    xAxis: {
      axisLine: { color: p.border },
      tickLine: { color: p.border },
      tickText: axisText,
    },
    yAxis: {
      axisLine: { color: p.border },
      tickLine: { color: p.border },
      tickText: axisText,
    },
    separator: { color: p.border },
    crosshair: {
      horizontal: { line: crosshairLine, text: crosshairText },
      vertical: { line: crosshairLine, text: crosshairText },
    },
    overlay: {
      point: {
        color: p.accent,
        borderColor: withAlpha(p.accent, 0.3),
        borderSize: 1,
        radius: 4,
        activeColor: p.accent,
        activeBorderColor: withAlpha(p.accent, 0.3),
        activeBorderSize: 4,
        activeRadius: 5,
      },
      line: { color: p.accent, size: 1.5 },
      rect: { color: withAlpha(p.accent, 0.1), borderColor: p.accent, borderSize: 1 },
      polygon: { color: withAlpha(p.accent, 0.1), borderColor: p.accent, borderSize: 1 },
      text: {
        color: p.text,
        size: 11,
        family: FONT_FAMILY,
        backgroundColor: 'transparent',
        borderColor: 'transparent',
        paddingLeft: 0,
        paddingRight: 0,
        paddingTop: 0,
        paddingBottom: 0,
      },
    },
  }
}
