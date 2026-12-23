/**
 * What a drawing's style can change, by kind, and how a style becomes chart-library styles.
 * Kept free of chart-library imports so stores and the toolbar can use it.
 */
import type { DrawingStyle, LineDash } from './drawings'
import { OVERLAY } from './overlays/names'

/** `#rrggbb` at the given opacity. Local, so this file loads without the theme store (and a DOM). */
function withAlpha(hex: string, alpha: number): string {
  const value = hex.replace('#', '')
  const channel = (i: number) => parseInt(value.slice(i, i + 2), 16)
  return `rgba(${channel(0)}, ${channel(2)}, ${channel(4)}, ${alpha})`
}

/** Offered colours, as on TradingView's quick palette. `undefined` is the theme's drawing colour. */
export const DRAWING_COLORS = [
  '#F23645',
  '#FF9800',
  '#FFEB3B',
  '#4CAF50',
  '#089981',
  '#00BCD4',
  '#2962FF',
  '#9C27B0',
  '#E91E63',
  '#787B86',
] as const

export const DRAWING_WIDTHS = [1, 2, 3, 4] as const
export const LINE_DASHES: readonly LineDash[] = ['solid', 'dashed', 'dotted']
export const TEXT_SIZES = [12, 14, 16, 20, 24, 28] as const
export const DEFAULT_TEXT_SIZE = 14

export const DASH_LABEL: Record<LineDash, string> = { solid: '實線', dashed: '虛線', dotted: '點線' }

/** Line patterns for the canvas, sized to the line's width so dots stay dots on thick lines. */
export function dashPattern(dash: LineDash | undefined, width: number): number[] {
  if (dash === 'dotted') return [Math.max(1, width), Math.max(3, width * 2)]
  return [Math.max(6, width * 4), Math.max(4, width * 3)]
}

/** Drawings whose line can be recoloured, thickened and dashed. */
const LINE_OVERLAYS: ReadonlySet<string> = new Set([
  'segment',
  'rayLine',
  'horizontalRayLine',
  'verticalStraightLine',
  'parallelStraightLine',
  OVERLAY.horizontalLine,
  OVERLAY.rect,
  OVERLAY.arrow,
  OVERLAY.path,
  OVERLAY.brush,
])

/**
 * What the toolbar over a selected drawing offers. Fibonacci keeps its fixed black-and-white
 * look (X116); the measure box and the position tools colour themselves by profit and loss.
 */
export function styleControls(overlay: string): { color: boolean; line: boolean; text: boolean } {
  if (overlay === OVERLAY.text) return { color: true, line: false, text: true }
  const line = LINE_OVERLAYS.has(overlay)
  return { color: line, line, text: false }
}

/**
 * The chart-library styles for a drawing. Every key is given, even for the theme's defaults: the
 * library merges new styles into old ones, so a key left out would keep a colour that was undone.
 */
export function overlayStyles(
  overlay: string,
  style: DrawingStyle | undefined,
  themeColor: string,
): Record<string, unknown> | undefined {
  if (!LINE_OVERLAYS.has(overlay)) return undefined
  const color = style?.color ?? themeColor
  const width = style?.width ?? 1.5
  const dashed = style?.dash === 'dashed' || style?.dash === 'dotted'
  const dashedValue = dashPattern(style?.dash, width)
  return {
    line: { color, size: width, style: dashed ? 'dashed' : 'solid', dashedValue },
    rect: {
      color: withAlpha(color, style?.color ? 0.12 : 0.1),
      borderColor: color,
      borderSize: style?.width ?? 1,
      borderStyle: dashed ? 'dashed' : 'solid',
      borderDashedValue: dashedValue,
    },
    polygon: { color, borderColor: color },
  }
}
