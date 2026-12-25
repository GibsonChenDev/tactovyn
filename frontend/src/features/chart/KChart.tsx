import { dispose, init, type Chart, type Crosshair, type KLineData, type OverlayEvent } from 'klinecharts'
import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { api, type Instrument } from '@/shared/api/client'
import { DISPLAY_TIME_ZONE } from '@/shared/lib/time'
import type { StructureLayer } from '@/features/strategy/structureLayer'
import type { TradeLayer } from '@/features/trading/tradeLayer'
import { useTradingUi } from '@/features/trading/tradingStore'
import { useTheme } from '@/shared/theme/theme'
import { Button } from '@/shared/ui/Button'
import {
  MAX_DRAWING_POINTS,
  REPEATING_TOOLS,
  TOOL_OVERLAY,
  useDrawings,
  type ChartId,
  type Drawing,
  type DrawingPoint,
} from './drawings'
import { overlayMode, useDrawingPrefs } from './drawingPrefs'
import { overlayStyles } from './drawingStyle'
import { defaultPosition, POSITION_ENTRY, simplifyStroke, strokeNeighbours, type PositionSide } from './drawingMath'
import { OVERLAY } from './overlays/names'
import {
  registerOverlays,
  type SessionsExtendData,
  type SignalExtendData,
  type StructureLevelExtendData,
  type StructureZoneExtendData,
  type SwingExtendData,
  type SwingLegExtendData,
  type TradeBoxExtendData,
  type TradeLineExtendData,
  type TradeMarkExtendData,
  type TextExtendData,
} from './overlays/register'
import { barFeeds, type BarFeed } from './barFeed'
import { chartRange, type ChartRange } from './chartRange'
import { charts, LOCATED_BARS_AFTER } from './chartRegistry'
import { barAt, viewOnScreen, type HeldView, type View } from './chartView'
import { inkOn, useChartBackground } from './chartBackground'
import { DrawingToolbar } from './DrawingToolbar'
import { currentPath, openPaths, type OpenPath } from './openPaths'
import { useTextEditor } from './textEditorStore'
import { useFibSettings, type FibStyle } from './fibSettings'
import { chartStyles, palette, refreshPalette, type CandleScheme } from './palette'
import { bucketOpenMs, TIMEFRAME_MS, TIMEFRAME_PERIOD, type Timeframe } from './timeframes'

const PAGE_SIZE = 800
/** Going to an old moment loads one page, with at least and at most this many bars after the moment. */
const BARS_PAST_MOMENT = { least: 200, most: 600 }
/** Empty space to the right of the newest bar. */
const RIGHT_GAP_PX = 80
const DRAWINGS_GROUP = 'drawings'
const TRADES_GROUP = 'trades'
const STRUCTURE_GROUP = 'structure'
const SESSIONS_ID = 'sessions'
const CANDLE_PANE = 'candle_pane'

/** The library clears the crosshair when the action carries no data; its type omits that case. */
const NO_CROSSHAIR = undefined as unknown as Crosshair

/** Built-in tools would otherwise leave permanent time/price tags on the axes for every drawing. */
const CLEAN_AXES = { needDefaultXAxisFigure: false, needDefaultYAxisFigure: false } as const

const FIB_OVERLAYS: ReadonlySet<string> = new Set([OVERLAY.fibRetracement, OVERLAY.fibExtension])

const POSITION_SIDE: Record<string, PositionSide> = {
  [OVERLAY.longPosition]: 'long',
  [OVERLAY.shortPosition]: 'short',
}

/** A new position's size on screen: stop this far from the entry, and this wide. */
const POSITION_RISK_PX = 40
const POSITION_WIDTH_PX = 160

/** A brush point is averaged with its neighbours this near, to steady the line. */
const BRUSH_STEADY_PX = 5
/** How far a brush stroke may move when its needless points are dropped. */
const BRUSH_TOLERANCE_PX = 0.25
/** A press that moves less than this is a click, not a stroke or a drag. Same as the library's. */
const CLICK_SLOP_PX = 5

/** Data a drawing's overlay draws from: the Fibonacci style, or a text drawing's words. */
function drawingExtendData(drawing: Pick<Drawing, 'overlay' | 'text' | 'style'>, fib: FibStyle): FibStyle | TextExtendData | undefined {
  if (FIB_OVERLAYS.has(drawing.overlay)) return fib
  if (drawing.overlay === OVERLAY.text) {
    return { text: drawing.text ?? '', color: drawing.style?.color ?? '', fontSize: drawing.style?.fontSize ?? 0 }
  }
  return undefined
}

/** Double-clicking a drawing opens its settings, as on TradingView: Fibonacci ratios, or a text's words. */
function openDrawingSettings(event: OverlayEvent<unknown>): void {
  if (FIB_OVERLAYS.has(event.overlay.name)) useFibSettings.getState().setDialogOpen(true)
  else if (event.overlay.name === OVERLAY.text) useTextEditor.getState().open(event.overlay.id)
}

type Status = 'loading' | 'ready' | 'empty' | 'error'

interface KChartProps {
  chartId: ChartId
  /** Bars come from this session, so nothing after its replay cursor can be loaded. */
  sessionId: string
  /** The session's replay position, to notice when loaded data is behind it. */
  cursorUtcMs: number
  instrument: Instrument
  timeframe: Timeframe
  london: boolean
  newyork: boolean
  syncCrosshair: boolean
  candleScheme: CandleScheme
  /** Price levels and fills of the simulated account. */
  tradeLayer: TradeLayer
  /** Swings, levels and signals the strategy has reported, for this chart's timeframe and range. */
  structureLayer: StructureLayer
  /** The stretch of time the chart needs structure for has changed. */
  onRangeChange: (chartId: ChartId, range: ChartRange | null) => void
}

function toKLine(bar: { open_utc_ms: number; open: string; high: string; low: string; close: string }): KLineData {
  // Numbers are for drawing only; calculations stay on the backend in exact units.
  return {
    timestamp: bar.open_utc_ms,
    open: Number(bar.open),
    high: Number(bar.high),
    low: Number(bar.low),
    close: Number(bar.close),
  }
}

/**
 * Copies of a drawing's points for the chart. The chart moves a dragged handle by changing its
 * point in place; sharing the stored objects would change the stored drawing behind the history's
 * back, and the drag would then look like no change at all.
 */
function chartPoints(points: DrawingPoint[]): DrawingPoint[] {
  return points.map((p) => ({ ...p }))
}

function overlayPoints(event: Pick<OverlayEvent<unknown>, 'overlay'>, count = Infinity): DrawingPoint[] | null {
  const points: DrawingPoint[] = []
  for (const point of event.overlay.points.slice(0, count)) {
    if (point.timestamp === undefined || point.value === undefined) return null
    points.push({ timestamp: point.timestamp, value: point.value })
  }
  return points
}

/**
 * The four points of a new Long/Short Position placed at `entry`: a stop and a target (2R) at a
 * fixed distance on screen, so the drawing starts readable at any zoom, and a right edge.
 */
function positionPoints(chart: Chart, side: PositionSide, entry: DrawingPoint | undefined): DrawingPoint[] | null {
  if (!entry) return null
  const at = [chart.convertToPixel({ timestamp: entry.timestamp, value: entry.value }, { paneId: CANDLE_PANE })].flat()[0]
  if (at?.x === undefined || at.y === undefined) return null
  const [riskEdge, rightEdge] = [
    chart.convertFromPixel([{ x: at.x, y: at.y + POSITION_RISK_PX }], { paneId: CANDLE_PANE }),
    chart.convertFromPixel([{ x: at.x + POSITION_WIDTH_PX, y: at.y }], { paneId: CANDLE_PANE }),
  ].map((p) => [p].flat()[0])
  const risk = Math.abs(entry.value - (riskEdge?.value ?? entry.value))
  const end = rightEdge?.timestamp
  if (!(risk > 0) || end === undefined) return null
  const { stop, target } = defaultPosition(side, entry.value, risk)
  return [
    entry,
    { timestamp: entry.timestamp, value: stop },
    { timestamp: entry.timestamp, value: target },
    { timestamp: end, value: entry.value },
  ]
}

/** A stroke just drawn, steadied and without the points that make no visible difference; null for a mere click. */
function brushPoints(chart: Chart, event: OverlayEvent<unknown>): DrawingPoint[] | null {
  const raw = event.overlay.points.filter((p) => p.timestamp !== undefined && p.value !== undefined) as (DrawingPoint & { dataIndex?: number })[]
  const barWidth = chart.getBarSpace().bar
  const heights = [chart.convertToPixel(raw.map((p) => ({ value: p.value })), { paneId: CANDLE_PANE })].flat()
  const pixels = raw.map((p, i) => ({ x: (p.dataIndex ?? 0) * barWidth, y: heights[i]?.y ?? 0 }))
  const span = (key: 'x' | 'y') => Math.max(...pixels.map((p) => p[key])) - Math.min(...pixels.map((p) => p[key]))
  if (pixels.length < 2 || span('x') + span('y') < CLICK_SLOP_PX) return null

  const reach = strokeNeighbours(pixels, BRUSH_STEADY_PX)
  const steady = <T,>(values: T[], pick: (value: T) => number) =>
    values.map((_, i) => {
      const around = values.slice(i - reach[i]!, i + reach[i]! + 1)
      return around.reduce((sum, value) => sum + pick(value), 0) / around.length
    })
  const [x, y] = [steady(pixels, (p) => p.x), steady(pixels, (p) => p.y)]
  const [timestamp, value] = [steady(raw, (p) => p.timestamp), steady(raw, (p) => p.value)]
  return simplifyStroke(x.map((_, i) => ({ x: x[i]!, y: y[i]! })), BRUSH_TOLERANCE_PX, MAX_DRAWING_POINTS).map((i) => ({
    timestamp: Math.round(timestamp[i]!),
    value: value[i]!,
  }))
}

/** A drawing is selected by a click, but not by the click that ends one while its tool stays armed. */
function selectDrawing(event: OverlayEvent<unknown>): void {
  const store = useDrawings.getState()
  if (store.activeTool === 'cursor') store.select(event.overlay.id)
}

export function KChart(props: KChartProps) {
  const { chartId, sessionId, cursorUtcMs, instrument, timeframe, london, newyork, syncCrosshair, candleScheme, tradeLayer, structureLayer, onRangeChange } =
    props
  const containerRef = useRef<HTMLDivElement>(null)
  const chartRef = useRef<Chart | null>(null)
  const pendingRef = useRef<string | null>(null)
  const [status, setStatus] = useState<Status>('loading')
  const [errorMessage, setErrorMessage] = useState('')
  const [dataVersion, setDataVersion] = useState(0)
  /** The last bar is the one at the replay position (see `BarFeed.atEdge`). */
  const [atEdge, setAtEdge] = useState(true)
  const background = useChartBackground((s) => s.background)
  const appTheme = useTheme((s) => s.theme)
  /** Changes whenever the canvas colours do, so everything drawn is drawn again. */
  const theme = `${appTheme} ${background ?? ''}`

  const drawings = useDrawings((s) => s.drawings)
  const selectedDrawing = useDrawings((s) => s.drawings.find((d) => d.id === s.selectedId))
  const showToolbar = !!selectedDrawing && selectedDrawing.chartId === chartId
  const hidden = useDrawings((s) => s.hidden)
  const activeTool = useDrawings((s) => s.activeTool)
  const fibLevels = useFibSettings((s) => s.levels)
  const fibExtendRight = useFibSettings((s) => s.extendRight)
  const pricePick = useTradingUi((s) => s.pricePick)
  const magnet = useDrawingPrefs((s) => s.magnet)
  const lockAll = useDrawingPrefs((s) => s.lockAll)
  /** Bumped after each drawing when the tool stays armed, to arm it again. */
  const [armCount, setArmCount] = useState(0)

  // The data loader reads the latest request target from a ref so one loader serves all changes.
  // Declared before the effects that trigger loads, so it is up to date when they run.
  const targetRef = useRef({ sessionId, timeframe })
  const syncRef = useRef(syncCrosshair)
  const cursorRef = useRef(cursorUtcMs)
  const tradeLayerRef = useRef(tradeLayer)
  const onRangeChangeRef = useRef(onRangeChange)
  useEffect(() => {
    onRangeChangeRef.current = onRangeChange
    tradeLayerRef.current = tradeLayer
    targetRef.current = { sessionId, timeframe }
    syncRef.current = syncCrosshair
    cursorRef.current = cursorUtcMs
  })

  // Create the chart once.
  useEffect(() => {
    const container = containerRef.current
    if (!container) return
    registerOverlays()
    const chart = init(container, {
      timezone: DISPLAY_TIME_ZONE,
      styles: chartStyles(refreshPalette()),
    })
    if (!chart) return
    chart.setOffsetRightDistance(RIGHT_GAP_PX)
    chartRef.current = chart
    charts.set(chartId, chart)

    const setEdge = (value: boolean) => {
      feed.atEdge = value
      setAtEdge(value)
    }
    /** The view to go to once its bars have arrived; null: the newest bar. */
    let going: View | null = null
    /** The view the chart was last brought to. */
    let held: HeldView | null = null
    const barsAfter = (view: View) =>
      view.barsAfter ?? Math.floor((chart.getSize(CANDLE_PANE, 'main')?.width ?? 0) / chart.getBarSpace().bar / 2)
    /** Bring a view onto the screen from the bars the chart has. */
    const show = (view: View, animationMs: number) => {
      const bars = chart.getDataList()
      if (!bars.length) return
      const [index, last] = [barAt(bars, view.utcMs), bars.length - 1]
      const right = index + barsAfter(view)
      if (feed.atEdge && right >= last) {
        // No more empty space than usual beyond the newest bar.
        chart.scrollToRealTime(animationMs)
        held = { ...view, shownAfter: last + RIGHT_GAP_PX / chart.getBarSpace().bar - index }
      } else {
        chart.scrollToDataIndex(right, animationMs)
        held = { ...view, shownAfter: right - index }
      }
    }
    const isLoading = () => feed.atEdge && feed.syncedTo === null
    /** Counts the times the chart started over; pages asked for before that are dropped. */
    let loads = 0
    let range: ChartRange | null = null
    const reportRange = () => {
      const next = chartRange(chart.getDataList(), chart.getVisibleRange(), feed.atEdge, feed.timeframe, range)
      if (next === range) return
      range = next
      onRangeChangeRef.current(chartId, next)
    }

    // Replay steps reach this chart through its feed (see barFeed.ts).
    const feed: BarFeed = {
      timeframe: targetRef.current.timeframe,
      syncedTo: null,
      atEdge: true,
      push: () => {},
      reload: () => {
        going = null
        held = null
        chart.resetData()
      },
      follow: () => {
        if (!feed.atEdge || isLoading()) {
          feed.reload()
          return
        }
        held = null
        chart.scrollToRealTime(160)
      },
      locate: (utcMs) => {
        const view: View = { utcMs, barsAfter: LOCATED_BARS_AFTER }
        const bars = chart.getDataList()
        const [first, last] = [bars[0]?.timestamp, bars.at(-1)?.timestamp]
        if (!isLoading() && first !== undefined && last !== undefined && first <= utcMs && (feed.atEdge || utcMs <= last)) {
          show(view, 200)
          return
        }
        going = view
        chart.resetData()
      },
    }
    barFeeds.set(chartId, feed)

    chart.setDataLoader({
      getBars: async ({ type, timestamp, callback }) => {
        // The library asks for older bars as "forward" and for newer ones as "backward".
        if (type === 'update') return
        const target = targetRef.current
        if (type === 'init') {
          // Another timeframe keeps showing the moment on screen. While one is still loading,
          // the bars on screen are those of the timeframe before it, and `going` is known.
          if (target.timeframe !== feed.timeframe && !isLoading()) {
            going = viewOnScreen(chart.getDataList(), chart.getVisibleRange(), feed.atEdge, feed.timeframe, held)
          }
          held = null
          loads += 1
          setStatus('loading')
          feed.timeframe = target.timeframe
          feed.syncedTo = null
          setEdge(true)
        }
        const [load, view] = [loads, type === 'init' ? going : null]
        const past = view && Math.min(Math.max(barsAfter(view), BARS_PAST_MOMENT.least), BARS_PAST_MOMENT.most)
        const until = view && past ? bucketOpenMs(view.utcMs, target.timeframe) + past * TIMEFRAME_MS[target.timeframe] : null
        /** The newest page is asked for: there is no moment to go to, or that page has it. */
        const newest = type === 'init' && (until === null || until >= cursorRef.current)
        const isCurrent = () =>
          load === loads && targetRef.current.sessionId === target.sessionId && targetRef.current.timeframe === target.timeframe
        try {
          const at =
            type === 'init'
              ? newest || until === null
                ? {}
                : { before: until }
              : timestamp === null
                ? {}
                : type === 'forward'
                  ? { before: timestamp }
                  : { after: timestamp }
          const page = await api.sessionBars(target.sessionId, target.timeframe, at, PAGE_SIZE)
          if (!isCurrent()) return // superseded by a newer request
          const behind = page.cursor_utc_ms < cursorRef.current
          if (newest && behind) {
            // The replay moved while this was loading: what arrived is already behind.
            chart.resetData()
            return
          }
          if (type === 'backward') {
            // The end of history is reached only if the replay did not move meanwhile.
            const reached = !page.has_more && !behind
            const bars = reached && page.partial ? [...page.bars, page.partial] : page.bars
            if (reached) {
              setEdge(true)
              feed.syncedTo = page.cursor_utc_ms
            }
            callback(bars.map(toKLine), { forward: false, backward: !reached })
          } else {
            const bars = page.partial ? [...page.bars, page.partial] : page.bars
            if (type === 'init' && !newest) setEdge(false)
            callback(bars.map(toKLine), { forward: page.has_more, backward: type === 'init' && !newest })
            if (type === 'init') {
              if (newest) feed.syncedTo = page.cursor_utc_ms
              going = null
              if (view) show(view, 0)
              setStatus(bars.length ? 'ready' : 'empty')
            }
          }
          reportRange()
          setDataVersion((v) => v + 1)
        } catch (error) {
          if (!isCurrent()) return
          if (type === 'init') {
            setErrorMessage(error instanceof Error ? error.message : '載入失敗。')
            setStatus('error')
          }
          callback([], { forward: type === 'forward', backward: type === 'backward' })
        }
      },
      subscribeBar: ({ callback }) => {
        feed.push = (bar) => {
          callback(toKLine(bar))
          setStatus('ready') // the first bar may arrive on a chart that started empty
        }
      },
      unsubscribeBar: () => {
        feed.push = () => {}
      },
    })

    chart.createOverlay({
      name: OVERLAY.sessions,
      id: SESSIONS_ID,
      groupId: 'system',
      lock: true,
      zLevel: -10,
      points: [{ timestamp: 0, value: 0 }],
      extendData: { london: false, newyork: false, barMs: TIMEFRAME_MS['1m'] } satisfies SessionsExtendData,
    })

    // Crosshair sync is by timestamp, not bar index: the two charts show different timeframes.
    const otherChart = () => charts.get(chartId === 'anchor' ? 'confirm' : 'anchor')
    const clearOther = () => otherChart()?.executeAction('onCrosshairChange', NO_CROSSHAIR)
    const onCrosshair = (data?: unknown) => {
      const other = otherChart()
      if (!other) return
      const crosshair = (data ?? {}) as Crosshair
      if (!syncRef.current || crosshair.x === undefined || crosshair.y === undefined) {
        clearOther()
        return
      }
      const point = [chart.convertFromPixel([{ x: crosshair.x, y: crosshair.y }], { paneId: CANDLE_PANE })].flat()[0]
      if (point?.timestamp === undefined) return
      const pixel = [
        other.convertToPixel({ timestamp: point.timestamp, value: point.value }, { paneId: CANDLE_PANE }),
      ].flat()[0]
      if (pixel?.x === undefined) return
      other.executeAction('onCrosshairChange', { x: pixel.x, y: pixel.y ?? 0, paneId: CANDLE_PANE })
    }
    chart.subscribeAction('onCrosshairChange', onCrosshair)
    chart.subscribeAction('onVisibleRangeChange', reportRange)
    container.addEventListener('mouseleave', clearOther)

    const observer = new ResizeObserver(() => chart.resize())
    observer.observe(container)
    return () => {
      observer.disconnect()
      container.removeEventListener('mouseleave', clearOther)
      charts.delete(chartId)
      barFeeds.delete(chartId)
      chartRef.current = null
      dispose(container)
    }
  }, [chartId])

  // Symbol and timeframe: each change reloads through the data loader.
  useEffect(() => {
    chartRef.current?.setSymbol({
      ticker: instrument.symbol,
      pricePrecision: instrument.price_digits,
      volumePrecision: 0,
      pipSize: Number(instrument.pip_size),
    })
  }, [sessionId, instrument])

  useEffect(() => {
    chartRef.current?.setPeriod(TIMEFRAME_PERIOD[timeframe])
  }, [timeframe])

  useEffect(() => {
    chartRef.current?.setStyles(chartStyles(refreshPalette(), candleScheme))
  }, [theme, candleScheme])

  // The price line belongs to the replay position; the last bar of an old stretch is not it.
  // New colours above bring the line back, so this follows them.
  useEffect(() => {
    chartRef.current?.setStyles({ candle: { priceMark: { last: { show: atEdge } } } })
  }, [atEdge, theme, candleScheme])

  // Session shading, on every timeframe up to 4H. On 4H the edges fall inside bars and are
  // placed by time, not rounded to a bar. On 1D and 1W a session is a slice of every bar,
  // so there is nothing to shade.
  useEffect(() => {
    const barMs = TIMEFRAME_MS[timeframe]
    const shown = barMs <= TIMEFRAME_MS['4H']
    chartRef.current?.overrideOverlay({
      id: SESSIONS_ID,
      extendData: { london: london && shown, newyork: newyork && shown, barMs } satisfies SessionsExtendData,
    })
  }, [london, newyork, timeframe, dataVersion])

  // Keep chart overlays equal to the drawings stored for this chart.
  useEffect(() => {
    const chart = chartRef.current
    if (!chart) return
    const store = useDrawings.getState()
    const mine = drawings.filter((d) => d.chartId === chartId && d.symbol === instrument.symbol)
    const fib: FibStyle = { levels: fibLevels, extendRight: fibExtendRight }
    const accent = palette().accent
    const existing = new Set(chart.getOverlays({ groupId: DRAWINGS_GROUP }).map((o) => o.id))
    for (const drawing of mine) {
      if (existing.has(drawing.id)) {
        chart.overrideOverlay({
          id: drawing.id,
          points: chartPoints(drawing.points),
          visible: !hidden,
          lock: lockAll || drawing.locked === true,
          mode: overlayMode(magnet, drawing.overlay),
          extendData: drawingExtendData(drawing, fib),
          styles: overlayStyles(drawing.overlay, drawing.style, accent),
        })
      } else {
        chart.createOverlay({
          name: drawing.overlay,
          id: drawing.id,
          groupId: DRAWINGS_GROUP,
          points: chartPoints(drawing.points),
          visible: !hidden,
          lock: lockAll || drawing.locked === true,
          mode: overlayMode(magnet, drawing.overlay),
          extendData: drawingExtendData(drawing, fib),
          styles: overlayStyles(drawing.overlay, drawing.style, accent),
          ...CLEAN_AXES,
          ...drawingHandlers(),
        })
      }
      existing.delete(drawing.id)
    }
    for (const id of existing) {
      if (id !== pendingRef.current) chart.removeOverlay({ id })
    }

    function drawingHandlers() {
      return {
        onPressedMoveEnd: (event: OverlayEvent<unknown>) => {
          const points = overlayPoints(event)
          if (points) store.updatePoints(event.overlay.id, points)
        },
        onClick: selectDrawing,
        onDoubleClick: openDrawingSettings,
        onDeselected: (event: OverlayEvent<unknown>) => {
          if (useDrawings.getState().selectedId === event.overlay.id) store.select(null)
        },
        // The library deletes on right-click by default; deletion must go through history.
        onRightClick: (event: OverlayEvent<unknown>) => event.preventDefault?.(),
      }
    }
  }, [drawings, hidden, chartId, instrument.symbol, dataVersion, fibLevels, fibExtendRight, magnet, lockAll, theme])

  // The account's levels and fills. Rebuilt from the given layer; the user cannot move them.
  useEffect(() => {
    const chart = chartRef.current
    if (!chart) return
    const stale = new Set(chart.getOverlays({ groupId: TRADES_GROUP }).map((o) => o.id))
    type Point = { timestamp: number; value: number }
    const draw = (id: string, name: string, at: Point | Point[], extendData: unknown, zLevel: number) => {
      const points = Array.isArray(at) ? at : [at]
      if (stale.delete(id)) chart.overrideOverlay({ id, points, extendData })
      else {
        chart.createOverlay({
          name,
          id,
          groupId: TRADES_GROUP,
          lock: true,
          zLevel,
          points,
          extendData,
          onClick: () => {
            // The × of a line. While a price is being picked the click means that price instead.
            if (!useTradingUi.getState().pricePick) tradeLayerRef.current.lines.find((line) => line.id === id)?.cancel?.()
          },
          // The library removes what is right-clicked unless told not to.
          onRightClick: (event) => event.preventDefault?.(),
        })
      }
    }
    // An open position's block runs to the last bar shown, which is the replay position.
    const lastBarMs = chart.getDataList().at(-1)?.timestamp
    for (const box of tradeLayer.boxes) {
      const from = bucketOpenMs(box.entryTimestamp, timeframe)
      const to = box.exitTimestamp !== null ? bucketOpenMs(box.exitTimestamp, timeframe) : Math.max(lastBarMs ?? from, from)
      const extendData: TradeBoxExtendData = { side: box.side, tone: box.tone, closed: box.exitPrice !== null, dim: box.dim, selected: box.selected }
      const points = [
        { timestamp: from, value: box.entryPrice },
        { timestamp: to, value: box.exitPrice ?? box.entryPrice },
        { timestamp: from, value: box.slPrice },
        { timestamp: from, value: box.tpPrice },
      ]
      draw(box.id, OVERLAY.tradeBox, points, extendData, 4)
    }
    for (const line of tradeLayer.lines) {
      const extendData: TradeLineExtendData = { kind: line.kind, label: line.label, draft: line.draft, dim: line.dim, cancellable: !!line.cancel }
      draw(line.id, OVERLAY.tradeLine, { timestamp: 0, value: line.price }, extendData, 5)
    }
    for (const mark of tradeLayer.marks) {
      const extendData: TradeMarkExtendData = { kind: mark.kind, side: mark.side, text: mark.text, tone: mark.tone, dim: mark.dim }
      // A fill happens inside a bar; the mark sits on that bar at the fill price.
      draw(mark.id, OVERLAY.tradeMark, { timestamp: bucketOpenMs(mark.timestamp, timeframe), value: mark.price }, extendData, 6)
    }
    for (const id of stale) chart.removeOverlay({ id })
  }, [tradeLayer, timeframe, dataVersion, theme])

  // The strategy's structure. Read-only, behind the account's levels.
  useEffect(() => {
    const chart = chartRef.current
    if (!chart) return
    const stale = new Set(chart.getOverlays({ groupId: STRUCTURE_GROUP }).map((o) => o.id))
    const draw = (id: string, name: string, points: { timestamp: number; value: number }[], extendData: unknown, zLevel: number) => {
      if (stale.delete(id)) chart.overrideOverlay({ id, points, extendData })
      else chart.createOverlay({ name, id, groupId: STRUCTURE_GROUP, lock: true, zLevel, points, extendData })
    }
    // Events carry the close time of the bar that revealed them; the chart places by open time.
    const barOf = (closeUtcMs: number) => bucketOpenMs(closeUtcMs - 1, timeframe)
    for (const zone of structureLayer.zones) {
      const points = [
        { timestamp: zone.fromTimestamp, value: zone.top },
        { timestamp: zone.toTimestamp === null ? zone.fromTimestamp : barOf(zone.toTimestamp), value: zone.bottom },
      ]
      draw(zone.id, OVERLAY.structureZone, points, { label: zone.label, faded: zone.faded, open: zone.toTimestamp === null } satisfies StructureZoneExtendData, 0)
    }
    for (const leg of structureLayer.legs) {
      const points = [
        { timestamp: leg.fromTimestamp, value: leg.fromPrice },
        { timestamp: leg.toTimestamp, value: leg.toPrice },
      ]
      draw(leg.id, OVERLAY.swingLeg, points, { pending: leg.pending } satisfies SwingLegExtendData, 1)
    }
    for (const swing of structureLayer.swings) {
      draw(swing.id, OVERLAY.swing, [{ timestamp: swing.timestamp, value: swing.price }], { kind: swing.kind, label: swing.label, strong: swing.strong } satisfies SwingExtendData, 1)
    }
    for (const level of structureLayer.levels) {
      const points = [
        { timestamp: level.fromTimestamp, value: level.price },
        { timestamp: barOf(level.toTimestamp), value: level.price },
      ]
      draw(level.id, OVERLAY.structureLevel, points, { label: level.label, labelSide: level.labelSide, faded: level.faded, failed: level.failed } satisfies StructureLevelExtendData, 2)
    }
    for (const signal of structureLayer.signals) {
      const point = { timestamp: barOf(signal.timestamp), value: signal.price }
      draw(signal.id, OVERLAY.signal, [point], { direction: signal.direction, text: signal.text } satisfies SignalExtendData, 3)
    }
    for (const id of stale) chart.removeOverlay({ id })
  }, [structureLayer, timeframe, dataVersion, theme])

  // Choosing a price for the order ticket: the next click on this chart gives its price.
  useEffect(() => {
    const container = containerRef.current
    const chart = chartRef.current
    if (!pricePick || !container || !chart) return
    let pressed: { x: number; y: number } | null = null
    const onMouseDown = (event: MouseEvent) => {
      if (event.button === 0) pressed = { x: event.clientX, y: event.clientY }
    }
    const onClick = (event: MouseEvent) => {
      event.stopPropagation()
      event.preventDefault()
      // Dragging the chart to look for the price also ends in a click; that one picks nothing.
      const moved = pressed ? Math.abs(event.clientX - pressed.x) + Math.abs(event.clientY - pressed.y) : 0
      if (moved >= CLICK_SLOP_PX) return
      const box = container.getBoundingClientRect()
      const point = [
        chart.convertFromPixel([{ x: event.clientX - box.left, y: event.clientY - box.top }], { paneId: CANDLE_PANE }),
      ].flat()[0]
      if (point?.value === undefined || !Number.isFinite(point.value) || point.value <= 0) return
      useTradingUi.getState().finishPricePick(point.value)
    }
    const onContextMenu = (event: MouseEvent) => {
      event.preventDefault()
      useTradingUi.getState().cancelPricePick()
    }
    container.addEventListener('mousedown', onMouseDown, true)
    container.addEventListener('click', onClick, true)
    container.addEventListener('contextmenu', onContextMenu, true)
    return () => {
      container.removeEventListener('mousedown', onMouseDown, true)
      container.removeEventListener('click', onClick, true)
      container.removeEventListener('contextmenu', onContextMenu, true)
    }
  }, [pricePick])

  // Arm the active drawing tool on this chart; whichever chart is clicked first takes the drawing.
  useEffect(() => {
    const container = containerRef.current
    const chart = chartRef.current
    if (!chart || !container || activeTool === 'cursor') return
    const id = crypto.randomUUID()
    const overlay = TOOL_OVERLAY[activeTool]
    const store = useDrawings.getState()
    const prefs = useDrawingPrefs.getState()
    const style = prefs.lastStyle[overlay]
    const repeats = REPEATING_TOOLS.has(activeTool)
    const isPath = overlay === OVERLAY.path
    const save = (drawingId: string, points: DrawingPoint[]) =>
      store.add({ id: drawingId, symbol: instrument.symbol, chartId, overlay, points, ...(style ? { style } : {}) })
    const rearm = () => setArmCount((n) => n + 1)

    // A path has no last step: it is ended by a double-click, a right-click, Enter or leaving the
    // tool, and keeps the points clicked until then but not the one following the mouse.
    const armed = () => (pendingRef.current === id ? chart.getOverlays({ id })[0] : undefined)
    const placed = () => (armed()?.currentStep ?? 1) - 1
    const endPath = (count: number) => {
      const drawn = chart.getOverlays({ id })[0]
      const points = drawn ? overlayPoints({ overlay: drawn }, count) : null
      pendingRef.current = null
      chart.removeOverlay({ id })
      // Under a new id: the chart still counts the overlay it drew as the one clicked last.
      if (points && points.length >= 2) save(crypto.randomUUID(), points)
    }
    const path: OpenPath = {
      placed,
      undoPoint: () => {
        const drawn = armed()
        const count = placed()
        if (!drawn || count === 0) return
        // The last clicked point goes; the one after it, which follows the mouse, moves up.
        drawn.points.splice(count - 1, 1)
        drawn.currentStep = count
        chart.overrideOverlay({ id, visible: true })
      },
      finish: () => {
        endPath(placed())
        rearm()
      },
    }
    // The second press of a double-click ends the path and adds no point of its own.
    let placedAtPress = 0
    const onMouseDown = () => {
      placedAtPress = placed()
      // A line runs on one chart: starting on the other ends it.
      const open = currentPath()
      if (open && open !== path) open.finish()
    }
    if (isPath) {
      openPaths.set(chartId, path)
      container.addEventListener('mousedown', onMouseDown, true)
    }

    pendingRef.current = id
    chart.createOverlay({
      name: overlay,
      id,
      groupId: DRAWINGS_GROUP,
      mode: overlayMode(prefs.magnet, overlay),
      styles: overlayStyles(overlay, style, palette().accent),
      extendData: overlay === OVERLAY.text ? drawingExtendData({ overlay, style }, useFibSettings.getState()) : undefined,
      ...CLEAN_AXES,
      onDrawEnd: (event) => {
        if (isPath) {
          endPath(placedAtPress)
          rearm()
          return
        }
        let points = overlay === OVERLAY.brush ? brushPoints(chart, event) : overlayPoints(event)
        pendingRef.current = null
        const side = POSITION_SIDE[overlay]
        if (points && side) points = positionPoints(chart, side, points[POSITION_ENTRY])
        if (points) save(id, points)
        else chart.removeOverlay({ id })
        if (repeats) {
          rearm()
          return
        }
        store.setTool('cursor')
        // A new text asks for its words at once.
        if (overlay === OVERLAY.text && points) useTextEditor.getState().open(id)
      },
      onPressedMoveEnd: (event) => {
        const points = overlayPoints(event)
        if (points) store.updatePoints(id, points)
      },
      onClick: selectDrawing,
      onDoubleClick: openDrawingSettings,
      onDeselected: () => {
        if (useDrawings.getState().selectedId === id) store.select(null)
      },
      onRightClick: (event) => {
        event.preventDefault?.()
        if (pendingRef.current !== id) return // drawn already
        if (isPath && placed() > 0) path.finish()
        else store.setTool('cursor')
      },
    })
    return () => {
      if (isPath) {
        openPaths.delete(chartId)
        container.removeEventListener('mousedown', onMouseDown, true)
      }
      // Not when the whole chart is gone, nor after this drawing was finished.
      if (chartRef.current !== chart || pendingRef.current !== id) return
      if (isPath) endPath(placed())
      else {
        pendingRef.current = null
        chart.removeOverlay({ id })
      }
    }
  }, [activeTool, chartId, instrument.symbol, armCount])

  // The magnet applies to a tool already armed, too.
  useEffect(() => {
    const id = pendingRef.current
    if (id && activeTool !== 'cursor') {
      chartRef.current?.overrideOverlay({ id, mode: overlayMode(magnet, TOOL_OVERLAY[activeTool]) })
    }
  }, [magnet, activeTool])

  return (
    <div
      className="relative size-full min-h-0 bg-bg"
      // On a chosen background, messages and tools over the chart take the colours that read on it.
      data-theme={background ? inkOn(background) : undefined}
      style={background ? ({ '--bg': background } as CSSProperties) : undefined}
      data-testid={`canvas-${chartId}`}
    >
      {pricePick ? (
        <div
          className="absolute top-2 left-1/2 z-10 flex -translate-x-1/2 items-center gap-1 rounded-md border border-border-strong bg-surface py-0.5 pr-0.5 pl-3 text-xs whitespace-nowrap text-text shadow-pop"
          data-testid={`pick-banner-${chartId}`}
        >
          點一下選擇{pricePick.label}
          <Button size="sm" variant="ghost" onClick={() => useTradingUi.getState().cancelPricePick()} data-testid={`pick-cancel-${chartId}`}>
            取消
          </Button>
        </div>
      ) : showToolbar && selectedDrawing ? (
        <DrawingToolbar drawing={selectedDrawing} />
      ) : null}
      <div
        ref={containerRef}
        className={pricePick ? 'size-full cursor-crosshair' : 'size-full'}
        data-testid={`chart-${chartId}`}
        data-status={status}
        role="img"
        aria-label={`${instrument.symbol} ${timeframe} K 線圖`}
      />
      {status === 'loading' ? (
        <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center text-xs text-muted">
          載入 K 線中…
        </div>
      ) : null}
      {status === 'empty' ? (
        <div className="absolute inset-0 z-10 flex items-center justify-center text-xs text-muted">
          起日之前沒有已收線的 {timeframe} K 線。
        </div>
      ) : null}
      {status === 'error' ? (
        <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-3 bg-bg/80">
          <p className="text-[13px] text-text">{errorMessage}</p>
          <Button size="sm" onClick={() => chartRef.current?.resetData()}>
            重新載入
          </Button>
        </div>
      ) : null}
    </div>
  )
}
