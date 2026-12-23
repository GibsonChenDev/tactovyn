import type { DeepPartial, Styles } from 'klinecharts'
import { tokensOf, useTheme, withAlpha } from '@/shared/theme/theme'
import { inkOn, mix, useChartBackground } from './chartBackground'

/**
 * Concrete colours for canvas drawing, resolved from the design tokens. On a background the user
 * chose, the theme that reads best on it supplies the colours, and what must stay quieter than
 * the text (axes, grid, hints) is mixed from the background itself.
 */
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

/** `color`: up green / down red. `mono`: black-and-white, up hollow / down solid. */
export type CandleScheme = 'color' | 'mono'

export const FONT_FAMILY =
  "'Inter Variable', Inter, 'PingFang TC', 'Microsoft JhengHei', 'Noto Sans TC', system-ui, sans-serif"

let current: ChartPalette | null = null

export function refreshPalette(): ChartPalette {
  const { background } = useChartBackground.getState()
  const theme = background ? inkOn(background) : useTheme.getState().theme
  const token = tokensOf(theme)
  const text = token('--text')
  current = {
    bg: background ?? token('--bg'),
    surface: token('--surface'),
    elevated: token('--elevated'),
    border: background ? mix(background, text, 0.18) : token('--border'),
    text,
    muted: background ? mix(background, text, 0.7) : token('--text-muted'),
    faint: background ? mix(background, text, 0.5) : token('--text-faint'),
    accent: token('--accent'),
    profit: token('--profit'),
    loss: token('--loss'),
    warning: token('--warning'),
    london: token('--london'),
    newyork: token('--newyork'),
    sessionFillAlpha: theme === 'light' ? 0.04 : 0.07,
  }
  return current
}

export function palette(): ChartPalette {
  return current ?? refreshPalette()
}

export function chartStyles(p: ChartPalette, scheme: CandleScheme = 'color'): DeepPartial<Styles> {
  const up = scheme === 'mono' ? p.text : p.profit
  const down = scheme === 'mono' ? p.text : p.loss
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
      // In mono the direction is carried by shape (hollow up, solid down), not colour.
      type: scheme === 'mono' ? 'candle_up_stroke' : 'candle_solid',
      bar: {
        upColor: up,
        downColor: down,
        noChangeColor: p.muted,
        upBorderColor: up,
        downBorderColor: down,
        noChangeBorderColor: p.muted,
        upWickColor: up,
        downWickColor: down,
        noChangeWickColor: p.muted,
      },
      priceMark: {
        high: { color: p.muted, textFamily: FONT_FAMILY },
        low: { color: p.muted, textFamily: FONT_FAMILY },
        last: {
          upColor: up,
          downColor: down,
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
