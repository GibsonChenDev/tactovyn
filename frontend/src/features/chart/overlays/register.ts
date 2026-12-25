/**
 * Custom chart overlays. Each overlay only turns time/price points into canvas
 * figures; the numbers come from `drawingMath` and `sessions`.
 */
import { registerFigure, registerOverlay, utils, type Chart, type Coordinate, type OverlayFigure } from 'klinecharts'
import { withAlpha } from '@/shared/theme/theme'
import {
  FIB_EXTENSION_LEVELS,
  FIB_MAJOR_LEVELS,
  fibExtension,
  fibSpan,
  fibRetracement,
  formatDuration,
  formatSigned,
  measure,
  nearPolyline,
  constrainPositionPoints,
  positionStats,
  POSITION_END,
  POSITION_ENTRY,
  POSITION_STOP,
  POSITION_TARGET,
  type PositionSide,
} from '../drawingMath'
import { MAX_DRAWING_POINTS, useDrawings } from '../drawings'
import { DEFAULT_TEXT_SIZE } from '../drawingStyle'
import { useFibSettings, type FibStyle } from '../fibSettings'
import { FONT_FAMILY, palette } from '../palette'
import { barPosition, SESSIONS, sessionWindows, type SessionId } from '../sessions'
import { OVERLAY } from './names'

export interface SessionsExtendData {
  london: boolean
  newyork: boolean
  /** Length of one bar of the chart's timeframe, to place session edges inside a bar. */
  barMs: number
}

export interface TradeLineExtendData {
  kind: 'entry' | 'sl' | 'tp' | 'limit'
  label: string
  draft: boolean
  dim: boolean
  /** Ends the label with an × that takes clicks. */
  cancellable: boolean
}

export interface TradeMarkExtendData {
  kind: 'entry' | 'exit'
  side: 'BUY' | 'SELL'
  text: string
  tone: 'profit' | 'loss' | 'neutral'
  dim: boolean
}

export interface TradeBoxExtendData {
  side: 'BUY' | 'SELL'
  tone: 'profit' | 'loss' | 'neutral'
  /** False while the position is open: there is no exit to draw a path to. */
  closed: boolean
  dim: boolean
  selected: boolean
}

/** Fibonacci drawings carry the current style so a settings change redraws them. */
export type FibExtendData = FibStyle

function fibStyleOf(extendData: unknown): FibStyle {
  const data = extendData as Partial<FibStyle> | undefined
  if (data && Array.isArray(data.levels)) return { levels: data.levels, extendRight: data.extendRight === true }
  const { levels, extendRight } = useFibSettings.getState()
  return { levels, extendRight }
}

/**
 * Half the height of the invisible band that takes clicks along a drawn edge. The library's own
 * tolerance is 2 px, which makes thin lines hard to pick.
 */
const HIT_HALF = 4

/** An invisible, clickable band along a horizontal or vertical edge. */
function hitBand(x1: number, y1: number, x2: number, y2: number): OverlayFigure {
  const horizontal = Math.abs(y2 - y1) <= Math.abs(x2 - x1)
  return {
    type: 'rect',
    attrs: horizontal
      ? { x: Math.min(x1, x2), y: y1 - HIT_HALF, width: Math.abs(x2 - x1), height: HIT_HALF * 2 }
      : { x: x1 - HIT_HALF, y: Math.min(y1, y2), width: HIT_HALF * 2, height: Math.abs(y2 - y1) },
    styles: { style: 'fill', color: 'rgba(0, 0, 0, 0)' },
  }
}

/** Draws nothing; takes clicks near a line of any shape. */
const HIT_LINE = 'tvHitLine'

/** A line through all of `points`, clickable a few px to either side. */
function polylineFigures(points: Coordinate[], styles: Record<string, unknown>): OverlayFigure[] {
  return [
    { type: 'line', attrs: { coordinates: points }, styles: { lineCap: 'round', lineJoin: 'round', ...styles }, ignoreEvent: true },
    { type: HIT_LINE, attrs: { coordinates: points } },
  ]
}

/**
 * A box whose inside never takes clicks: only its four edges do. A filled inside would sit over
 * every drawing within it and make those impossible to select.
 */
function boxFigures(x: number, y: number, width: number, height: number, styles: Record<string, unknown>): OverlayFigure[] {
  return [
    { type: 'rect', attrs: { x, y, width, height }, styles, ignoreEvent: true },
    hitBand(x, y, x + width, y),
    hitBand(x, y + height, x + width, y + height),
    hitBand(x, y, x, y + height),
    hitBand(x + width, y, x + width, y + height),
  ]
}

/** Shortest level line, so a swing drawn almost straight up still shows its levels. */
const FIB_MIN_WIDTH = 24

/** A level's line, and its ratio and price to the left of the line as on TradingView. */
function fibLevelFigures(
  from: number,
  to: number,
  y: number,
  text: string,
  color: string,
  major: boolean,
): OverlayFigure[] {
  return [
    {
      type: 'line',
      attrs: { coordinates: [{ x: from, y }, { x: to, y }] },
      styles: { color: withAlpha(color, major ? 0.95 : 0.55), size: 1 },
      ignoreEvent: true,
    },
    hitBand(from, y, to, y),
    {
      type: 'text',
      attrs: { x: from - 4, y, text, align: 'right', baseline: 'middle' },
      styles: pillStyle(color),
      ignoreEvent: true,
    },
  ]
}

function fibLabel(level: number, price: number, precision: number): string {
  return `${level} (${price.toFixed(precision)})`
}

export interface TextExtendData {
  text: string
  color?: string
  fontSize?: number
}

/** The colour a drawing was given, or the theme's drawing colour. */
function lineColorOf(styles: unknown): string {
  const color = (styles as { line?: { color?: unknown } } | null)?.line?.color
  return typeof color === 'string' ? color : palette().accent
}

/** Placeholder shown in a text drawing that has no words yet. */
export const TEXT_PLACEHOLDER = '文字'

export interface SwingExtendData {
  kind: 'HIGH' | 'LOW'
  /** HH, LH, HL or LL, written beyond the ring. */
  label?: string
  /** In the accent colour, and far enough out to leave room for the label of a line from here. */
  strong?: boolean
}

export interface SwingLegExtendData {
  /** The leg still runs to an extreme that is not confirmed. */
  pending: boolean
}

export interface StructureLevelExtendData {
  label: string
  labelSide: 'above' | 'below'
  faded: boolean
  /** Not a break after all: grey, and with a cross where a break has its dot. */
  failed?: boolean
}

export interface StructureZoneExtendData {
  label: string
  faded: boolean
  /** It has not ended: it runs on past the latest bar. */
  open: boolean
}

export interface SignalExtendData {
  direction: 'LONG' | 'SHORT'
  text: string
}

export interface MarkerExtendData {
  text: string
  position: 'above' | 'below'
}

function precisionOf(chart: Chart): number {
  return chart.getSymbol()?.pricePrecision ?? 2
}

function pipSizeOf(chart: Chart): number {
  const value = chart.getSymbol()?.pipSize
  return typeof value === 'number' ? value : 0.0001
}

const labelStyle = (color: string) => ({
  color,
  size: 11,
  family: FONT_FAMILY,
  backgroundColor: 'transparent',
  borderColor: 'transparent',
})

/** A label that stays readable on top of candles: its own small backdrop. */
const pillStyle = (color: string, dim = false) => ({
  color,
  size: 11,
  family: FONT_FAMILY,
  backgroundColor: withAlpha(palette().bg, dim ? 0.4 : 0.82),
  borderColor: 'transparent',
  paddingLeft: 4,
  paddingRight: 4,
  paddingTop: 2,
  paddingBottom: 2,
  borderRadius: 3,
})

/** Side of the box around a line's ×. */
const CLOSE_SIZE = 15

/** An × in a small box centred at (`x`, `y`). Only an invisible square around it takes clicks. */
function closeFigures(x: number, y: number, color: string): OverlayFigure[] {
  const half = CLOSE_SIZE / 2
  const arm = 3
  const stroke = (dy: number): OverlayFigure => ({
    type: 'line',
    attrs: { coordinates: [{ x: x - arm, y: y - dy }, { x: x + arm, y: y + dy }] },
    styles: { style: 'solid', size: 1.5, color, lineCap: 'round' },
    ignoreEvent: true,
  })
  return [
    {
      type: 'rect',
      attrs: { x: x - half, y: y - half, width: CLOSE_SIZE, height: CLOSE_SIZE },
      styles: { style: 'stroke_fill', color: withAlpha(palette().bg, 0.9), borderColor: color, borderSize: 1, borderRadius: 3 },
      ignoreEvent: true,
    },
    stroke(arm),
    stroke(-arm),
    {
      type: 'rect',
      attrs: { x: x - half - 3, y: y - half - 3, width: CLOSE_SIZE + 6, height: CLOSE_SIZE + 6 },
      styles: { style: 'fill', color: 'rgba(0, 0, 0, 0)' },
    },
  ]
}

/** Index of the first bar at or after `timestamp`. */
function barIndexAt(chart: Chart, timestamp: number): number {
  const bars = chart.getDataList()
  let lo = 0
  let hi = bars.length
  while (lo < hi) {
    const mid = (lo + hi) >>> 1
    if ((bars[mid]?.timestamp ?? 0) < timestamp) lo = mid + 1
    else hi = mid
  }
  return lo
}

let registered = false

export function registerOverlays(): void {
  if (registered) return
  registered = true

  registerFigure<{ coordinates: Coordinate[] }>({
    name: HIT_LINE,
    draw: () => {},
    checkEventOn: (coordinate, attrs) => nearPolyline(coordinate, attrs.coordinates, HIT_HALF),
  })

  registerOverlay({
    name: OVERLAY.horizontalLine,
    totalStep: 2,
    needDefaultPointFigure: true,
    needDefaultXAxisFigure: false,
    needDefaultYAxisFigure: false,
    createPointFigures: ({ chart, coordinates, overlay, bounding }) => {
      const point = coordinates[0]
      const value = overlay.points[0]?.value
      if (!point || value === undefined) return []
      return [
        {
          type: 'line',
          ignoreEvent: true,
          attrs: { coordinates: [{ x: 0, y: point.y }, { x: bounding.width, y: point.y }] },
        },
        hitBand(0, point.y, bounding.width, point.y),
        {
          type: 'text',
          attrs: {
            x: bounding.width - 6,
            y: point.y - 3,
            text: value.toFixed(precisionOf(chart)),
            align: 'right',
            baseline: 'bottom',
          },
          styles: labelStyle(lineColorOf(overlay.styles)),
          ignoreEvent: true,
        },
      ]
    },
  })

  registerOverlay({
    name: OVERLAY.rect,
    totalStep: 3,
    needDefaultPointFigure: true,
    needDefaultXAxisFigure: false,
    needDefaultYAxisFigure: false,
    createPointFigures: ({ coordinates }) => {
      const [a, b] = coordinates
      if (!a || !b) return []
      return boxFigures(Math.min(a.x, b.x), Math.min(a.y, b.y), Math.abs(b.x - a.x), Math.abs(b.y - a.y), {
        style: 'stroke_fill',
      })
    },
  })

  // Connected line segments, one more for each click. It has no last step of its own: the chart
  // component ends it, and only the most points a drawing may have ends it here.
  registerOverlay({
    name: OVERLAY.path,
    totalStep: MAX_DRAWING_POINTS + 1,
    needDefaultPointFigure: true,
    needDefaultXAxisFigure: false,
    needDefaultYAxisFigure: false,
    createPointFigures: ({ coordinates }) => (coordinates.length < 2 ? [] : polylineFigures(coordinates, {})),
  })

  // Freehand: pressed, dragged, released. The library places the points between bars, by time.
  registerOverlay({
    name: OVERLAY.brush,
    totalStep: 2,
    drawingMode: 'continuous',
    needDefaultPointFigure: false,
    needDefaultXAxisFigure: false,
    needDefaultYAxisFigure: false,
    createPointFigures: ({ chart, coordinates, overlay }) => {
      if (coordinates.length < 2) return []
      // The library reads a position as "this far into the bar" but draws it from the bar's
      // centre, half a bar to the right of the mouse.
      const shift = chart.getBarSpace().bar / 2
      const stroke = coordinates.map(({ x, y }) => ({ x: x - shift, y }))
      const figures = polylineFigures(stroke, {})
      if (useDrawings.getState().selectedId === overlay.id) {
        // A stroke has no handles to drag; its ends are marked to show that it is selected.
        for (const end of [stroke[0]!, stroke.at(-1)!]) {
          figures.push({
            type: 'circle',
            attrs: { ...end, r: 4 },
            styles: { style: 'stroke_fill', color: palette().bg, borderColor: lineColorOf(overlay.styles), borderSize: 1.5 },
            ignoreEvent: true,
          })
        }
      }
      return figures
    },
  })

  // An arrow: a line with a filled head at its second point.
  registerOverlay({
    name: OVERLAY.arrow,
    totalStep: 3,
    needDefaultPointFigure: true,
    needDefaultXAxisFigure: false,
    needDefaultYAxisFigure: false,
    createPointFigures: ({ coordinates, overlay }) => {
      const [a, b] = coordinates
      if (!a || !b) return []
      const angle = Math.atan2(b.y - a.y, b.x - a.x)
      const size = (overlay.styles as { line?: { size?: number } } | null)?.line?.size ?? 1.5
      const length = 8 + size * 3
      const spread = Math.PI / 7
      const head = [
        b,
        { x: b.x - length * Math.cos(angle - spread), y: b.y - length * Math.sin(angle - spread) },
        { x: b.x - length * Math.cos(angle + spread), y: b.y - length * Math.sin(angle + spread) },
      ]
      // The shaft stops inside the head so a thick line does not poke through its tip.
      const shaftEnd = { x: b.x - (length * 0.6) * Math.cos(angle), y: b.y - (length * 0.6) * Math.sin(angle) }
      const color = lineColorOf(overlay.styles)
      return [
        { type: 'line', attrs: { coordinates: [a, shaftEnd] } },
        { type: 'polygon', attrs: { coordinates: head }, styles: { style: 'fill', color } },
      ]
    },
  })

  // Text placed at one point. The words come from the drawing; empty shows a placeholder.
  registerOverlay<TextExtendData>({
    name: OVERLAY.text,
    totalStep: 2,
    needDefaultPointFigure: false,
    needDefaultXAxisFigure: false,
    needDefaultYAxisFigure: false,
    createPointFigures: ({ coordinates, overlay }) => {
      const point = coordinates[0]
      if (!point) return []
      const data = overlay.extendData ?? { text: '' }
      const size = data.fontSize || DEFAULT_TEXT_SIZE
      const empty = !data.text?.trim()
      const color = empty ? withAlpha(palette().muted, 0.9) : (data.color || palette().text)
      const lines = empty ? [TEXT_PLACEHOLDER] : data.text.split('\n')
      const lineHeight = Math.round(size * 1.3)
      return lines.map(
        (text, i): OverlayFigure => ({
          type: 'text',
          attrs: { x: point.x, y: point.y + i * lineHeight, text: text || ' ', align: 'left', baseline: 'top' },
          styles: {
            color,
            size,
            family: FONT_FAMILY,
            weight: 500,
            backgroundColor: 'transparent',
            borderColor: 'transparent',
            paddingLeft: 2,
            paddingRight: 2,
            paddingTop: 1,
            paddingBottom: 1,
          },
        }),
      )
    },
  })

  registerPosition(OVERLAY.longPosition, 'long')
  registerPosition(OVERLAY.shortPosition, 'short')

  registerOverlay({
    name: OVERLAY.fibRetracement,
    totalStep: 3,
    needDefaultPointFigure: true,
    needDefaultXAxisFigure: false,
    needDefaultYAxisFigure: false,
    createPointFigures: ({ chart, coordinates, overlay, bounding }) => {
      const [ca, cb] = coordinates
      const a = overlay.points[0]?.value
      const b = overlay.points[1]?.value
      if (!ca || !cb || a === undefined || b === undefined) return []
      const p = palette()
      const precision = precisionOf(chart)
      const style = fibStyleOf(overlay.extendData)
      const { from, to } = fibSpan(ca.x, cb.x, bounding.width, style.extendRight, FIB_MIN_WIDTH)
      const figures: OverlayFigure[] = [
        {
          type: 'line',
          attrs: { coordinates: [ca, cb] },
          styles: { style: 'dashed', color: withAlpha(p.text, 0.6), size: 1 },
          ignoreEvent: true,
        },
      ]
      for (const { level, price } of fibRetracement(a, b, style.levels)) {
        const y = cb.y + (ca.y - cb.y) * level
        figures.push(...fibLevelFigures(from, to, y, fibLabel(level, price, precision), p.text, FIB_MAJOR_LEVELS.has(level)))
      }
      return figures
    },
  })

  registerOverlay({
    name: OVERLAY.fibExtension,
    totalStep: 4,
    needDefaultPointFigure: true,
    needDefaultXAxisFigure: false,
    needDefaultYAxisFigure: false,
    createPointFigures: ({ chart, coordinates, overlay, bounding, yAxis }) => {
      const p = palette()
      const [ca, cb, cc] = coordinates
      if (!ca || !cb) return []
      const guides: OverlayFigure[] = [
        {
          type: 'line',
          attrs: { coordinates: cc ? [ca, cb, cc] : [ca, cb] },
          styles: { style: 'dashed', color: withAlpha(p.text, 0.6), size: 1 },
          ignoreEvent: true,
        },
      ]
      const a = overlay.points[0]?.value
      const b = overlay.points[1]?.value
      const c = overlay.points[2]?.value
      if (!cc || !yAxis || a === undefined || b === undefined || c === undefined) return guides
      const precision = precisionOf(chart)
      const { extendRight } = fibStyleOf(overlay.extendData)
      const left = Math.min(ca.x, cb.x, cc.x)
      const right = Math.max(ca.x, cb.x, cc.x)
      const { from, to } = fibSpan(left, right, bounding.width, extendRight, FIB_MIN_WIDTH)
      const figures = guides
      for (const { level, price } of fibExtension(a, b, c, FIB_EXTENSION_LEVELS)) {
        const y = yAxis.convertToPixel(price)
        figures.push(...fibLevelFigures(from, to, y, fibLabel(level, price, precision), p.text, level === 1 || level === 1.618))
      }
      return figures
    },
  })

  registerOverlay({
    name: OVERLAY.measure,
    totalStep: 3,
    needDefaultPointFigure: true,
    needDefaultXAxisFigure: false,
    needDefaultYAxisFigure: false,
    createPointFigures: ({ chart, coordinates, overlay, bounding }) => {
      const [ca, cb] = coordinates
      const [pa, pb] = overlay.points
      if (!ca || !cb || !pa || !pb) return []
      if (pa.value === undefined || pb.value === undefined) return []
      const p = palette()
      const result = measure(
        { price: pa.value, timestamp: pa.timestamp ?? 0, index: barIndexAt(chart, pa.timestamp ?? 0) },
        { price: pb.value, timestamp: pb.timestamp ?? 0, index: barIndexAt(chart, pb.timestamp ?? 0) },
        pipSizeOf(chart),
      )
      const color = result.priceDelta >= 0 ? p.profit : p.loss
      const arrow = result.priceDelta >= 0 ? '▲' : '▼'
      const precision = precisionOf(chart)
      const lines = [
        `${arrow} ${formatSigned(result.priceDelta, precision)}  (${formatSigned(result.percent, 2)}%)`,
        `${formatSigned(result.pips, 1)} pips`,
        `${Math.abs(result.bars)} bars · ${formatDuration(result.durationMs)}`,
      ]
      const boxWidth = 168
      const boxHeight = 58
      const centerX = (ca.x + cb.x) / 2
      const boxX = Math.max(4, Math.min(bounding.width - boxWidth - 4, centerX - boxWidth / 2))
      const below = cb.y >= ca.y
      const rawY = below ? Math.max(ca.y, cb.y) + 8 : Math.min(ca.y, cb.y) - boxHeight - 8
      const boxY = Math.max(4, Math.min(bounding.height - boxHeight - 4, rawY))
      return [
        ...boxFigures(Math.min(ca.x, cb.x), Math.min(ca.y, cb.y), Math.abs(cb.x - ca.x), Math.abs(cb.y - ca.y), {
          style: 'stroke_fill',
          color: withAlpha(color, 0.12),
          borderColor: withAlpha(color, 0.7),
        }),
        {
          type: 'rect',
          attrs: { x: boxX, y: boxY, width: boxWidth, height: boxHeight },
          styles: { style: 'stroke_fill', color: p.elevated, borderColor: p.border, borderRadius: 6 },
          ignoreEvent: true,
        },
        ...lines.map(
          (text, i): OverlayFigure => ({
            type: 'text',
            attrs: { x: boxX + 10, y: boxY + 9 + i * 15, text, baseline: 'top' },
            styles: labelStyle(i === 0 ? color : p.text),
            ignoreEvent: true,
          }),
        ),
      ]
    },
  })

  // Session shading: one locked overlay per chart, drawn from the visible bars.
  registerOverlay<SessionsExtendData>({
    name: OVERLAY.sessions,
    totalStep: 1,
    lock: true,
    needDefaultPointFigure: false,
    needDefaultXAxisFigure: false,
    needDefaultYAxisFigure: false,
    createPointFigures: ({ chart, overlay, bounding, xAxis }) => {
      const toggles = overlay.extendData
      const bars = chart.getDataList()
      const range = chart.getVisibleRange()
      const first = bars[Math.max(0, range.from)]
      const last = bars[Math.min(bars.length - 1, Math.max(0, range.to - 1))]
      if (!xAxis || !first || !last) return []
      const p = palette()
      const { bar, halfBar } = chart.getBarSpace()
      const openTimes = bars.map((b) => b.timestamp)
      // Left edge of the bar, plus the part of the bar already elapsed.
      const xAt = (position: number) => {
        const index = Math.floor(position)
        return xAxis.convertToPixel(index) - halfBar + (position - index) * bar
      }
      const figures: OverlayFigure[] = []
      const ids: SessionId[] = ['london', 'newyork']
      for (const id of ids) {
        if (!toggles[id]) continue
        const color = id === 'london' ? p.london : p.newyork
        const definition = SESSIONS[id]
        const windows = sessionWindows(definition, first.timestamp, last.timestamp)
        for (const window of windows) {
          const open = barPosition(openTimes, toggles.barMs, window.openUtcMs)
          const close = barPosition(openTimes, toggles.barMs, window.closeUtcMs)
          if (close <= open) continue // no bars in this session (holiday / gap)
          const x1 = xAt(open)
          const x2 = xAt(close)
          const width = x2 - x1
          figures.push({
            type: 'rect',
            attrs: { x: x1, y: 0, width, height: bounding.height },
            styles: { style: 'fill', color: withAlpha(color, p.sessionFillAlpha) },
            ignoreEvent: true,
          })
          for (const x of [x1, x2]) {
            figures.push({
              type: 'line',
              attrs: { coordinates: [{ x, y: 0 }, { x, y: bounding.height }] },
              styles: { style: 'dashed', color: withAlpha(color, 0.55), size: 1, dashedValue: [4, 4] },
              ignoreEvent: true,
            })
          }
          // Labels sit on two rows (London below, NY above) and shorten as the session
          // narrows, so they never collide when zoomed out.
          const y = bounding.height - (id === 'london' ? 6 : 20)
          const style = { ...labelStyle(color), size: 10 }
          if (width >= 170) {
            figures.push(
              {
                type: 'text',
                attrs: { x: x1 + 4, y, text: `${definition.label} Open`, align: 'left', baseline: 'bottom' },
                styles: style,
                ignoreEvent: true,
              },
              {
                type: 'text',
                attrs: { x: x2 - 4, y, text: `${definition.label} Close`, align: 'right', baseline: 'bottom' },
                styles: style,
                ignoreEvent: true,
              },
            )
          } else if (width >= 48) {
            figures.push({
              type: 'text',
              attrs: { x: x1 + 4, y, text: definition.label, align: 'left', baseline: 'bottom' },
              styles: style,
              ignoreEvent: true,
            })
          }
        }
      }
      return figures
    },
  })

  // A locked label anchored to a time/price: the primitive strategy events will use.
  registerOverlay<MarkerExtendData>({
    name: OVERLAY.marker,
    totalStep: 2,
    lock: true,
    needDefaultPointFigure: false,
    needDefaultXAxisFigure: false,
    needDefaultYAxisFigure: false,
    createPointFigures: ({ coordinates, overlay }) => {
      const point = coordinates[0]
      if (!point) return []
      const p = palette()
      const above = overlay.extendData.position === 'above'
      const direction = above ? -1 : 1
      const tip = point.y + direction * 5
      const base = point.y + direction * 12
      return [
        {
          type: 'polygon',
          attrs: {
            coordinates: [
              { x: point.x, y: tip },
              { x: point.x - 4.5, y: base },
              { x: point.x + 4.5, y: base },
            ],
          },
          styles: { style: 'fill', color: p.warning },
          ignoreEvent: true,
        },
        {
          type: 'text',
          attrs: {
            x: point.x,
            y: base + direction * 3,
            text: overlay.extendData.text,
            align: 'center',
            baseline: above ? 'bottom' : 'top',
          },
          styles: { ...labelStyle(p.warning), size: 10 },
          ignoreEvent: true,
        },
      ]
    },
  })
  // A price level of the simulated account: entry, stop, target or a resting limit order.
  registerOverlay<TradeLineExtendData>({
    name: OVERLAY.tradeLine,
    totalStep: 2,
    lock: true,
    needDefaultPointFigure: false,
    needDefaultXAxisFigure: false,
    needDefaultYAxisFigure: false,
    createPointFigures: ({ chart, coordinates, overlay, bounding }) => {
      const point = coordinates[0]
      const value = overlay.points[0]?.value
      if (!point || value === undefined) return []
      const p = palette()
      const data = overlay.extendData
      const base = data.kind === 'sl' ? p.loss : data.kind === 'tp' ? p.profit : data.kind === 'limit' ? p.accent : p.muted
      const alpha = data.dim ? 0.28 : 1
      const color = withAlpha(base, alpha)
      const text = `${data.label}  ${value.toFixed(precisionOf(chart))}`
      // Near the top the label goes under the line, clear of the price legend.
      const below = point.y < 40
      const labelEnd = 8 + 4 + utils.calcTextWidth(text, 11, 'normal', FONT_FAMILY) + 4
      return [
        {
          type: 'line',
          attrs: { coordinates: [{ x: 0, y: point.y }, { x: bounding.width, y: point.y }] },
          styles: { style: 'dashed', dashedValue: data.draft ? [2, 4] : [6, 4], size: 1, color },
          ignoreEvent: true,
        },
        ...(data.cancellable ? closeFigures(labelEnd + 3 + CLOSE_SIZE / 2, below ? point.y + 10 : point.y - 10, color) : []),
        {
          type: 'text',
          attrs: { x: 8, y: below ? point.y + 3 : point.y - 3, text, align: 'left', baseline: below ? 'top' : 'bottom' },
          styles: {
            color,
            size: 11,
            family: FONT_FAMILY,
            backgroundColor: withAlpha(p.bg, data.dim ? 0.4 : 0.78),
            borderColor: 'transparent',
            paddingLeft: 4,
            paddingRight: 4,
            paddingTop: 1,
            paddingBottom: 1,
            borderRadius: 3,
          },
          ignoreEvent: true,
        },
      ]
    },
  })

  // One trade as a block, the way a position tool shows it: a green zone from the entry
  // to the target and a red zone from the entry to the stop, as wide as the trade lasted.
  // Points: entry, end (exit, or the replay position while open), stop, target.
  registerOverlay<TradeBoxExtendData>({
    name: OVERLAY.tradeBox,
    totalStep: 5,
    lock: true,
    needDefaultPointFigure: false,
    needDefaultXAxisFigure: false,
    needDefaultYAxisFigure: false,
    createPointFigures: ({ chart, coordinates, overlay }) => {
      const [entry, end, stop, target] = coordinates
      if (!entry || !end || !stop || !target) return []
      const p = palette()
      const data = overlay.extendData
      const precision = precisionOf(chart)
      // A trade closed within its entry bar still gets a visible width.
      const left = entry.x
      const right = Math.max(end.x, left + 10)
      const width = right - left
      const fill = data.dim ? 0.04 : data.selected ? 0.2 : 0.12
      const edge = data.dim ? 0.2 : 0.85
      const zone = (y: number, color: string): OverlayFigure => ({
        type: 'rect',
        attrs: { x: left, y: Math.min(entry.y, y), width, height: Math.abs(y - entry.y) },
        styles: { style: 'fill', color: withAlpha(color, fill) },
        ignoreEvent: true,
      })
      const level = (y: number, color: string, dashed: boolean): OverlayFigure => ({
        type: 'line',
        attrs: { coordinates: [{ x: left, y }, { x: right, y }] },
        styles: { style: dashed ? 'dashed' : 'solid', dashedValue: [3, 3], size: 1, color: withAlpha(color, edge) },
        ignoreEvent: true,
      })
      const figures: OverlayFigure[] = [
        zone(target.y, p.profit),
        zone(stop.y, p.loss),
        level(target.y, p.profit, false),
        level(stop.y, p.loss, false),
        level(entry.y, p.text, true),
      ]
      if (data.closed) {
        // From the fill to where the trade actually ended.
        const toned = data.tone === 'profit' ? p.profit : data.tone === 'loss' ? p.loss : p.text
        figures.push({
          type: 'line',
          attrs: { coordinates: [{ x: left, y: entry.y }, { x: right, y: end.y }] },
          styles: { style: 'dashed', dashedValue: [2, 3], size: 1, color: withAlpha(toned, data.dim ? 0.2 : 0.7) },
          ignoreEvent: true,
        })
      }
      // Prices are written when there is room for them, or when the trade is the chosen one.
      // They sit just left of the block, each on its own line, so the candles inside stay clear.
      const entryValue = overlay.points[0]?.value
      const stopValue = overlay.points[2]?.value
      const targetValue = overlay.points[3]?.value
      const roomy = width >= 96 && Math.abs(target.y - stop.y) >= 44
      if ((data.selected || (roomy && !data.dim)) && entryValue !== undefined && stopValue !== undefined && targetValue !== undefined) {
        const label = (y: number, text: string, color: string): OverlayFigure => ({
          type: 'text',
          attrs: { x: left - 6, y, text, align: 'right', baseline: 'middle' },
          styles: pillStyle(withAlpha(color, data.dim ? 0.5 : 1), data.dim),
          ignoreEvent: true,
        })
        figures.push(
          label(target.y, `停利 ${targetValue.toFixed(precision)}`, p.profit),
          label(entry.y, `${data.side === 'BUY' ? '買進' : '賣出'} ${entryValue.toFixed(precision)}`, p.text),
          label(stop.y, `停損 ${stopValue.toFixed(precision)}`, p.loss),
        )
      }
      return figures
    },
  })

  // Where a trade was filled or closed. Entries point in the trade's direction.
  registerOverlay<TradeMarkExtendData>({
    name: OVERLAY.tradeMark,
    totalStep: 2,
    lock: true,
    needDefaultPointFigure: false,
    needDefaultXAxisFigure: false,
    needDefaultYAxisFigure: false,
    createPointFigures: ({ coordinates, overlay }) => {
      const point = coordinates[0]
      if (!point) return []
      const p = palette()
      const data = overlay.extendData
      const alpha = data.dim ? 0.3 : 1
      const toned = withAlpha(data.tone === 'profit' ? p.profit : data.tone === 'loss' ? p.loss : p.text, alpha)
      const figures: OverlayFigure[] = []
      // Buys are marked from below, sells from above, so the mark never covers the price.
      const direction = data.side === 'BUY' ? 1 : -1
      if (data.kind === 'entry') {
        const color = withAlpha(data.side === 'BUY' ? p.profit : p.loss, alpha)
        const tip = point.y + direction * 4
        const base = point.y + direction * 13
        figures.push(
          {
            type: 'polygon',
            attrs: { coordinates: [{ x: point.x, y: tip }, { x: point.x - 5, y: base }, { x: point.x + 5, y: base }] },
            styles: { style: 'fill', color },
            ignoreEvent: true,
          },
          {
            type: 'text',
            attrs: { x: point.x, y: base + direction * 3, text: data.text, align: 'center', baseline: direction === 1 ? 'top' : 'bottom' },
            styles: { ...pillStyle(color, data.dim), size: 10 },
            ignoreEvent: true,
          },
        )
      } else {
        figures.push(
          {
            type: 'circle',
            attrs: { x: point.x, y: point.y, r: 4 },
            styles: { style: 'stroke_fill', color: withAlpha(p.bg, alpha), borderColor: toned, borderSize: 1.5 },
            ignoreEvent: true,
          },
          {
            type: 'text',
            // Beyond the exit, on the side away from the trade's entry.
            attrs: { x: point.x, y: point.y - direction * 9, text: data.text, align: 'center', baseline: direction === 1 ? 'bottom' : 'top' },
            styles: pillStyle(toned, data.dim),
            ignoreEvent: true,
          },
        )
      }
      return figures
    },
  })

  // A confirmed swing high or low of the strategy: a small ring just beyond the wick.
  registerOverlay<SwingExtendData>({
    name: OVERLAY.swing,
    totalStep: 2,
    lock: true,
    needDefaultPointFigure: false,
    needDefaultXAxisFigure: false,
    needDefaultYAxisFigure: false,
    createPointFigures: ({ coordinates, overlay }) => {
      const point = coordinates[0]
      if (!point) return []
      const p = palette()
      const high = overlay.extendData.kind === 'HIGH'
      const y = point.y + (high ? -7 : 7)
      const strong = overlay.extendData.strong === true
      const gap = strong ? 11 : 5
      const figures: OverlayFigure[] = [
        {
          type: 'circle',
          attrs: { x: point.x, y, r: 2.5 },
          styles: { style: 'stroke', borderColor: strong ? p.accent : withAlpha(p.text, 0.62), borderSize: 1.2, color: 'transparent' },
          ignoreEvent: true,
        },
      ]
      const label = overlay.extendData.label
      if (label) {
        figures.push({
          type: 'text',
          attrs: { x: point.x, y: y + (high ? -gap : gap), text: label, align: 'center', baseline: high ? 'bottom' : 'top' },
          styles: { ...labelStyle(strong ? p.accent : withAlpha(p.text, 0.86)), size: 10, weight: 600 },
          ignoreEvent: true,
        })
      }
      return figures
    },
  })

  // The move between two swings of the strategy. Solid once both ends are confirmed; dashed
  // while it still runs to an extreme that can move.
  registerOverlay<SwingLegExtendData>({
    name: OVERLAY.swingLeg,
    totalStep: 3,
    lock: true,
    needDefaultPointFigure: false,
    needDefaultXAxisFigure: false,
    needDefaultYAxisFigure: false,
    createPointFigures: ({ coordinates, overlay }) => {
      const [from, to] = coordinates
      if (!from || !to) return []
      const pending = overlay.extendData.pending
      return [
        {
          type: 'line',
          attrs: { coordinates: [{ x: from.x, y: from.y }, { x: to.x, y: to.y }] },
          styles: {
            style: pending ? 'dashed' : 'solid',
            dashedValue: [4, 4],
            size: 1.25,
            color: withAlpha(palette().text, pending ? 0.42 : 0.6),
          },
          ignoreEvent: true,
        },
      ]
    },
  })

  // A structure level the strategy saw broken: from the swing that made it to the bar
  // whose close crossed it.
  registerOverlay<StructureLevelExtendData>({
    name: OVERLAY.structureLevel,
    totalStep: 3,
    lock: true,
    needDefaultPointFigure: false,
    needDefaultXAxisFigure: false,
    needDefaultYAxisFigure: false,
    createPointFigures: ({ coordinates, overlay }) => {
      const [from, to] = coordinates
      if (!from || !to) return []
      const p = palette()
      const { faded, failed } = overlay.extendData
      const color = failed ? withAlpha(p.muted, 0.95) : withAlpha(p.accent, faded ? 0.4 : 0.95)
      const cross = [-1, 1].map((slope) => ({ coordinates: [-3.5, 3.5].map((d) => ({ x: to.x + d, y: from.y + d * slope })) }))
      const figures: OverlayFigure[] = [
        {
          type: 'line',
          attrs: { coordinates: [{ x: from.x, y: from.y }, { x: to.x, y: from.y }] },
          styles: { style: 'dashed', dashedValue: [5, 3], size: 1, color },
          ignoreEvent: true,
        },
        failed
          ? { type: 'line', attrs: cross, styles: { style: 'solid', size: 1.5, color }, ignoreEvent: true }
          : { type: 'circle', attrs: { x: to.x, y: from.y, r: 2 }, styles: { style: 'fill', color }, ignoreEvent: true },
      ]
      // The label runs along the line on the side the layer says there is room on.
      const below = overlay.extendData.labelSide === 'below'
      figures.push({
        type: 'text',
        attrs: { x: to.x + 3, y: from.y + (below ? 4 : -4), text: overlay.extendData.label, align: 'right', baseline: below ? 'top' : 'bottom' },
        styles: { ...labelStyle(color), size: 10, backgroundColor: withAlpha(p.bg, 0.72), paddingLeft: 3, paddingRight: 3, paddingTop: 1, paddingBottom: 1, borderRadius: 3 },
        ignoreEvent: true,
      })
      return figures
    },
  })

  // A stretch of prices the strategy marks, from the wave it belongs to up to the bar that
  // ended it. While it stands it runs on to the right edge, where price can come back to it.
  registerOverlay<StructureZoneExtendData>({
    name: OVERLAY.structureZone,
    totalStep: 3,
    lock: true,
    needDefaultPointFigure: false,
    needDefaultXAxisFigure: false,
    needDefaultYAxisFigure: false,
    createPointFigures: ({ coordinates, bounding, overlay }) => {
      const [from, to] = coordinates
      if (!from || !to) return []
      const p = palette()
      const { label, faded, open } = overlay.extendData
      const right = open ? Math.max(bounding.width, to.x) : to.x
      const width = Math.max(right - from.x, 2)
      const top = Math.min(from.y, to.y)
      const height = Math.abs(to.y - from.y)
      const figures: OverlayFigure[] = [
        {
          type: 'rect',
          attrs: { x: from.x, y: top, width, height },
          styles: {
            style: 'stroke_fill',
            color: withAlpha(p.accent, faded ? 0.05 : 0.13),
            borderColor: withAlpha(p.accent, faded ? 0.25 : 0.6),
            borderSize: 1,
          },
          ignoreEvent: true,
        },
      ]
      // In the middle of what can be seen of it, so the name is there wherever the chart stands.
      const left = Math.max(from.x, 0)
      const shown = Math.min(right, bounding.width) - left
      if (shown >= 28 && height >= 14) {
        figures.push({
          type: 'text',
          attrs: { x: left + shown / 2, y: top + height / 2, text: label, align: 'center', baseline: 'middle' },
          styles: { ...labelStyle(withAlpha(p.accent, faded ? 0.5 : 0.95)), size: 11, weight: 600 },
          ignoreEvent: true,
        })
      }
      return figures
    },
  })

  // A completed strategy signal: an arrow beyond the bar that completed it. It is a fact
  // about structure, not an order.
  registerOverlay<SignalExtendData>({
    name: OVERLAY.signal,
    totalStep: 2,
    lock: true,
    needDefaultPointFigure: false,
    needDefaultXAxisFigure: false,
    needDefaultYAxisFigure: false,
    createPointFigures: ({ chart, coordinates, overlay }) => {
      const point = coordinates[0]
      const timestamp = overlay.points[0]?.timestamp
      if (!point || timestamp === undefined) return []
      const p = palette()
      const long = overlay.extendData.direction === 'LONG'
      // Clear of the bar itself: below its low for a long signal, above its high for a short.
      const bar = chart.getDataList()[barIndexAt(chart, timestamp)]
      let edge = point.y
      if (bar && bar.timestamp === timestamp) {
        const pixel = [chart.convertToPixel({ timestamp, value: long ? bar.low : bar.high }, { paneId: 'candle_pane' })].flat()[0]
        if (pixel?.y !== undefined) edge = pixel.y
      }
      const direction = long ? 1 : -1
      const tip = edge + direction * 8
      const base = edge + direction * 17
      return [
        {
          type: 'polygon',
          attrs: {
            coordinates: [
              { x: point.x, y: tip },
              { x: point.x - 5.5, y: base },
              { x: point.x + 5.5, y: base },
            ],
          },
          styles: { style: 'fill', color: p.accent },
          ignoreEvent: true,
        },
        {
          type: 'text',
          attrs: { x: point.x, y: base + direction * 3, text: overlay.extendData.text, align: 'center', baseline: long ? 'top' : 'bottom' },
          styles: { ...labelStyle(p.accent), size: 10, weight: 600 },
          ignoreEvent: true,
        },
      ]
    },
  })
}

/**
 * Long/Short Position, as on TradingView: entry, stop and target on the left edge and the right
 * edge on the entry line. One click places it; the stop and target are set by the caller.
 */
function registerPosition(name: string, side: PositionSide): void {
  registerOverlay({
    name,
    totalStep: 2,
    needDefaultPointFigure: true,
    needDefaultXAxisFigure: false,
    needDefaultYAxisFigure: false,
    performEventPressedMove: ({ points, performPointIndex }) => constrainPositionPoints(points, performPointIndex),
    createPointFigures: ({ chart, coordinates, overlay, bounding }) => {
      const ce = coordinates[POSITION_ENTRY]
      const cs = coordinates[POSITION_STOP]
      const ct = coordinates[POSITION_TARGET]
      const cend = coordinates[POSITION_END]
      const entry = overlay.points[POSITION_ENTRY]?.value
      const stop = overlay.points[POSITION_STOP]?.value
      const target = overlay.points[POSITION_TARGET]?.value
      if (!ce || !cs || !ct || !cend || entry === undefined || stop === undefined || target === undefined) return []
      const p = palette()
      const precision = precisionOf(chart)
      const stats = positionStats(entry, stop, target, pipSizeOf(chart))
      const left = Math.min(ce.x, cend.x)
      const width = Math.max(Math.abs(cend.x - ce.x), 1)
      const box = (y1: number, y2: number, color: string) =>
        boxFigures(left, Math.min(y1, y2), width, Math.abs(y2 - y1), {
          style: 'stroke_fill',
          color: withAlpha(color, 0.18),
          borderColor: withAlpha(color, 0.5),
          borderSize: 1,
        })
      // Labels stay inside the chart when the box runs off its right edge (text width estimated).
      const centerOf = (text: string) => {
        const half = text.length * 3.6 + 6
        return Math.max(half, Math.min(bounding.width - half, left + width / 2))
      }
      const label = (y: number, above: boolean, text: string, color: string): OverlayFigure => ({
        type: 'text',
        attrs: { x: centerOf(text), y: y + (above ? -4 : 4), text, align: 'center', baseline: above ? 'bottom' : 'top' },
        styles: { ...pillStyle('#ffffff'), backgroundColor: color },
        ignoreEvent: true,
      })
      const targetAbove = ct.y <= cs.y
      const pct = (v: number) => v.toFixed(2)
      const pips = (v: number) => v.toFixed(1)
      const ratio = stats.ratio === null ? '—' : stats.ratio.toFixed(2)
      const sideText = side === 'long' ? '多' : '空'
      const entryText = `${sideText} ${entry.toFixed(precision)}  風報比 ${ratio}`
      return [
        ...box(ce.y, ct.y, p.profit),
        ...box(ce.y, cs.y, p.loss),
        {
          type: 'line',
          attrs: { coordinates: [{ x: left, y: ce.y }, { x: left + width, y: ce.y }] },
          styles: { color: withAlpha(p.text, 0.7), size: 1 },
          ignoreEvent: true,
        },
        hitBand(left, ce.y, left + width, ce.y),
        label(
          ct.y,
          targetAbove,
          `目標 ${target.toFixed(precision)}  ${pct(stats.rewardPercent)}%  ${pips(stats.rewardPips)} pips`,
          withAlpha(p.profit, 0.9),
        ),
        label(
          cs.y,
          !targetAbove,
          `停損 ${stop.toFixed(precision)}  ${pct(stats.riskPercent)}%  ${pips(stats.riskPips)} pips`,
          withAlpha(p.loss, 0.9),
        ),
        {
          type: 'text',
          attrs: { x: centerOf(entryText), y: ce.y, text: entryText, align: 'center', baseline: 'middle' },
          styles: { ...pillStyle(p.text), backgroundColor: withAlpha(p.elevated, 0.92) },
          ignoreEvent: true,
        },
      ]
    },
  })
}
