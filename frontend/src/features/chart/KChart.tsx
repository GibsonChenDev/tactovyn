import { dispose, init, type Chart, type Crosshair, type KLineData, type OverlayEvent } from 'klinecharts'
import { useEffect, useRef, useState } from 'react'
import { api, type Instrument } from '@/shared/api/client'
import { DISPLAY_TIME_ZONE } from '@/shared/lib/time'
import type { StructureLayer } from '@/features/strategy/structureLayer'
import type { TradeLayer } from '@/features/trading/tradeLayer'
import { useTradingUi } from '@/features/trading/tradingStore'
import { useTheme } from '@/shared/theme/theme'
import { Button } from '@/shared/ui/Button'
import { TOOL_OVERLAY, useDrawings, type ChartId, type DrawingPoint } from './drawings'
import { OVERLAY } from './overlays/names'
import {
  registerOverlays,
  type SessionsExtendData,
  type SignalExtendData,
  type StructureLevelExtendData,
  type SwingExtendData,
  type TradeBoxExtendData,
  type TradeLineExtendData,
  type TradeMarkExtendData,
} from './overlays/register'
import { barFeeds, type BarFeed } from './barFeed'
import { charts } from './chartRegistry'
import { FibToolbar } from './FibSettingsDialog'
import { useFibSettings, type FibStyle } from './fibSettings'
import { chartStyles, refreshPalette, type CandleScheme } from './palette'
import { bucketOpenMs, TIMEFRAME_MS, TIMEFRAME_PERIOD, type Timeframe } from './timeframes'

const PAGE_SIZE = 800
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

/** Style data for a drawing's overlay: only Fibonacci drawings take any. */
function drawingExtendData(overlay: string, fib: FibStyle): FibStyle | undefined {
  return FIB_OVERLAYS.has(overlay) ? fib : undefined
}

/** Double-clicking a Fibonacci drawing opens its settings, as on TradingView. */
function openFibSettings(event: OverlayEvent<unknown>): void {
  if (FIB_OVERLAYS.has(event.overlay.name)) useFibSettings.getState().setDialogOpen(true)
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
  /** Swings, levels and signals the strategy has reported, for this chart's timeframe. */
  structureLayer: StructureLayer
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

function overlayPoints(event: OverlayEvent<unknown>): DrawingPoint[] | null {
  const points: DrawingPoint[] = []
  for (const point of event.overlay.points) {
    if (point.timestamp === undefined || point.value === undefined) return null
    points.push({ timestamp: point.timestamp, value: point.value })
  }
  return points
}

export function KChart(props: KChartProps) {
  const { chartId, sessionId, cursorUtcMs, instrument, timeframe, london, newyork, syncCrosshair, candleScheme, tradeLayer, structureLayer } =
    props
  const containerRef = useRef<HTMLDivElement>(null)
  const chartRef = useRef<Chart | null>(null)
  const pendingRef = useRef<string | null>(null)
  const [status, setStatus] = useState<Status>('loading')
  const [errorMessage, setErrorMessage] = useState('')
  const [dataVersion, setDataVersion] = useState(0)
  const theme = useTheme((s) => s.theme)

  const drawings = useDrawings((s) => s.drawings)
  const selectedDrawing = useDrawings((s) => s.drawings.find((d) => d.id === s.selectedId))
  const showFibToolbar =
    !!selectedDrawing && selectedDrawing.chartId === chartId && FIB_OVERLAYS.has(selectedDrawing.overlay)
  const hidden = useDrawings((s) => s.hidden)
  const activeTool = useDrawings((s) => s.activeTool)
  const fibLevels = useFibSettings((s) => s.levels)
  const fibExtendRight = useFibSettings((s) => s.extendRight)
  const pricePick = useTradingUi((s) => s.pricePick)

  // The data loader reads the latest request target from a ref so one loader serves all changes.
  // Declared before the effects that trigger loads, so it is up to date when they run.
  const targetRef = useRef({ sessionId, timeframe })
  const syncRef = useRef(syncCrosshair)
  const cursorRef = useRef(cursorUtcMs)
  useEffect(() => {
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
    chartRef.current = chart
    charts.set(chartId, chart)

    // Replay steps reach this chart through its feed (see barFeed.ts).
    const feed: BarFeed = {
      timeframe: targetRef.current.timeframe,
      syncedTo: null,
      push: () => {},
      reload: () => chart.resetData(),
    }
    barFeeds.set(chartId, feed)

    chart.setDataLoader({
      getBars: async ({ type, timestamp, callback }) => {
        const target = targetRef.current
        const isCurrent = () =>
          targetRef.current.sessionId === target.sessionId && targetRef.current.timeframe === target.timeframe
        if (type !== 'init' && type !== 'forward') {
          callback([], { forward: false, backward: false })
          return
        }
        if (type === 'init') {
          setStatus('loading')
          feed.timeframe = target.timeframe
          feed.syncedTo = null
        }
        try {
          const before = type === 'forward' && timestamp !== null ? timestamp : undefined
          const page = await api.sessionBars(target.sessionId, target.timeframe, before, PAGE_SIZE)
          if (!isCurrent()) return // superseded by a newer session/timeframe request
          if (type === 'init' && page.cursor_utc_ms < cursorRef.current) {
            // The replay moved while this was loading: what arrived is already behind.
            chart.resetData()
            return
          }
          const bars = page.partial ? [...page.bars, page.partial] : page.bars
          callback(bars.map(toKLine), { forward: page.has_more, backward: false })
          if (type === 'init') {
            feed.syncedTo = page.cursor_utc_ms
            setStatus(bars.length ? 'ready' : 'empty')
          }
          setDataVersion((v) => v + 1)
        } catch (error) {
          if (!isCurrent()) return
          if (type === 'init') {
            setErrorMessage(error instanceof Error ? error.message : '載入失敗。')
            setStatus('error')
          }
          callback([], { forward: type !== 'init', backward: false })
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
    const existing = new Set(chart.getOverlays({ groupId: DRAWINGS_GROUP }).map((o) => o.id))
    for (const drawing of mine) {
      if (existing.has(drawing.id)) {
        chart.overrideOverlay({
          id: drawing.id,
          points: drawing.points,
          visible: !hidden,
          extendData: drawingExtendData(drawing.overlay, fib),
        })
      } else {
        chart.createOverlay({
          name: drawing.overlay,
          id: drawing.id,
          groupId: DRAWINGS_GROUP,
          points: drawing.points,
          visible: !hidden,
          extendData: drawingExtendData(drawing.overlay, fib),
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
        onSelected: (event: OverlayEvent<unknown>) => store.select(event.overlay.id),
        onDoubleClick: openFibSettings,
        onDeselected: (event: OverlayEvent<unknown>) => {
          if (useDrawings.getState().selectedId === event.overlay.id) store.select(null)
        },
        // The library deletes on right-click by default; deletion must go through history.
        onRightClick: (event: OverlayEvent<unknown>) => event.preventDefault?.(),
      }
    }
  }, [drawings, hidden, chartId, instrument.symbol, dataVersion, fibLevels, fibExtendRight])

  // The account's levels and fills. Rebuilt from the given layer; the user cannot move them.
  useEffect(() => {
    const chart = chartRef.current
    if (!chart) return
    const stale = new Set(chart.getOverlays({ groupId: TRADES_GROUP }).map((o) => o.id))
    type Point = { timestamp: number; value: number }
    const draw = (id: string, name: string, at: Point | Point[], extendData: unknown, zLevel: number) => {
      const points = Array.isArray(at) ? at : [at]
      if (stale.delete(id)) chart.overrideOverlay({ id, points, extendData })
      else chart.createOverlay({ name, id, groupId: TRADES_GROUP, lock: true, zLevel, points, extendData })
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
      const extendData: TradeLineExtendData = { kind: line.kind, label: line.label, draft: line.draft, dim: line.dim }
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
    for (const swing of structureLayer.swings) {
      draw(swing.id, OVERLAY.swing, [{ timestamp: swing.timestamp, value: swing.price }], { kind: swing.kind } satisfies SwingExtendData, 1)
    }
    for (const level of structureLayer.levels) {
      const points = [
        { timestamp: level.fromTimestamp, value: level.price },
        { timestamp: barOf(level.toTimestamp), value: level.price },
      ]
      draw(level.id, OVERLAY.structureLevel, points, { label: level.label, labelSide: level.labelSide, faded: level.faded } satisfies StructureLevelExtendData, 2)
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
    const onClick = (event: MouseEvent) => {
      event.stopPropagation()
      event.preventDefault()
      const box = container.getBoundingClientRect()
      const point = [
        chart.convertFromPixel([{ x: event.clientX - box.left, y: event.clientY - box.top }], { paneId: CANDLE_PANE }),
      ].flat()[0]
      if (point?.value === undefined || !Number.isFinite(point.value) || point.value <= 0) return
      pricePick.onPick(point.value)
      useTradingUi.getState().cancelPricePick()
    }
    container.addEventListener('click', onClick, true)
    return () => container.removeEventListener('click', onClick, true)
  }, [pricePick])

  // Arm the active drawing tool on this chart; whichever chart is clicked first takes the drawing.
  useEffect(() => {
    const chart = chartRef.current
    if (!chart) return
    if (pendingRef.current) {
      chart.removeOverlay({ id: pendingRef.current })
      pendingRef.current = null
    }
    if (activeTool === 'cursor') return
    const id = crypto.randomUUID()
    const overlay = TOOL_OVERLAY[activeTool]
    const store = useDrawings.getState()
    pendingRef.current = id
    chart.createOverlay({
      name: overlay,
      id,
      groupId: DRAWINGS_GROUP,
      ...CLEAN_AXES,
      onDrawEnd: (event) => {
        const points = overlayPoints(event)
        pendingRef.current = null
        if (points) store.add({ id, symbol: instrument.symbol, chartId, overlay, points })
        else chart.removeOverlay({ id })
        store.setTool('cursor')
      },
      onPressedMoveEnd: (event) => {
        const points = overlayPoints(event)
        if (points) store.updatePoints(id, points)
      },
      onSelected: () => store.select(id),
      onDoubleClick: openFibSettings,
      onDeselected: () => {
        if (useDrawings.getState().selectedId === id) store.select(null)
      },
      onRightClick: (event) => event.preventDefault?.(),
    })
  }, [activeTool, chartId, instrument.symbol])

  return (
    <div className="relative size-full min-h-0">
      {showFibToolbar && selectedDrawing ? <FibToolbar drawingId={selectedDrawing.id} /> : null}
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
