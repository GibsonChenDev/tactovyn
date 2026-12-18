import { dispose, init, type Chart, type Crosshair, type KLineData, type OverlayEvent } from 'klinecharts'
import { useEffect, useRef, useState } from 'react'
import { api, type Dataset, type Instrument } from '@/shared/api/client'
import { useTheme } from '@/shared/theme/theme'
import { Button } from '@/shared/ui/Button'
import { TOOL_OVERLAY, useDrawings, type ChartId, type DrawingPoint } from './drawings'
import { OVERLAY } from './overlays/names'
import { registerOverlays, type MarkerExtendData, type SessionsExtendData } from './overlays/register'
import { charts } from './chartRegistry'
import { chartStyles, refreshPalette, type CandleScheme } from './palette'
import { TIMEFRAME_PERIOD, isIntraday, type Timeframe } from './timeframes'

const DISPLAY_TIME_ZONE = 'Asia/Taipei'
const PAGE_SIZE = 800
const DRAWINGS_GROUP = 'drawings'
const MARKERS_GROUP = 'markers'
const SESSIONS_ID = 'sessions'
const CANDLE_PANE = 'candle_pane'

/** The library clears the crosshair when the action carries no data; its type omits that case. */
const NO_CROSSHAIR = undefined as unknown as Crosshair

/** Built-in tools would otherwise leave permanent time/price tags on the axes for every drawing. */
const CLEAN_AXES = { needDefaultXAxisFigure: false, needDefaultYAxisFigure: false } as const

type Status = 'loading' | 'ready' | 'empty' | 'error'

interface KChartProps {
  chartId: ChartId
  dataset: Dataset
  instrument: Instrument
  timeframe: Timeframe
  london: boolean
  newyork: boolean
  dayMarkers: boolean
  syncCrosshair: boolean
  candleScheme: CandleScheme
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
  const { chartId, dataset, instrument, timeframe, london, newyork, dayMarkers, syncCrosshair, candleScheme } =
    props
  const containerRef = useRef<HTMLDivElement>(null)
  const chartRef = useRef<Chart | null>(null)
  const pendingRef = useRef<string | null>(null)
  const [status, setStatus] = useState<Status>('loading')
  const [errorMessage, setErrorMessage] = useState('')
  const [dataVersion, setDataVersion] = useState(0)
  const theme = useTheme((s) => s.theme)

  const drawings = useDrawings((s) => s.drawings)
  const hidden = useDrawings((s) => s.hidden)
  const activeTool = useDrawings((s) => s.activeTool)

  // The data loader reads the latest request target from a ref so one loader serves all changes.
  // Declared before the effects that trigger loads, so it is up to date when they run.
  const targetRef = useRef({ datasetId: dataset.id, timeframe })
  const syncRef = useRef(syncCrosshair)
  useEffect(() => {
    targetRef.current = { datasetId: dataset.id, timeframe }
    syncRef.current = syncCrosshair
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

    chart.setDataLoader({
      getBars: async ({ type, timestamp, callback }) => {
        const target = targetRef.current
        const isCurrent = () =>
          targetRef.current.datasetId === target.datasetId && targetRef.current.timeframe === target.timeframe
        if (type !== 'init' && type !== 'forward') {
          callback([], { forward: false, backward: false })
          return
        }
        if (type === 'init') setStatus('loading')
        try {
          const before = type === 'forward' && timestamp !== null ? timestamp : undefined
          const page = await api.pocBars(target.datasetId, target.timeframe, before, PAGE_SIZE)
          if (!isCurrent()) return // superseded by a newer symbol/timeframe request
          callback(page.bars.map(toKLine), { forward: page.has_more, backward: false })
          if (type === 'init') setStatus(page.bars.length ? 'ready' : 'empty')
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
    })

    chart.createOverlay({
      name: OVERLAY.sessions,
      id: SESSIONS_ID,
      groupId: 'system',
      lock: true,
      zLevel: -10,
      points: [{ timestamp: 0, value: 0 }],
      extendData: { london: false, newyork: false } satisfies SessionsExtendData,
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
  }, [dataset.id, instrument])

  useEffect(() => {
    chartRef.current?.setPeriod(TIMEFRAME_PERIOD[timeframe])
  }, [timeframe])

  useEffect(() => {
    chartRef.current?.setStyles(chartStyles(refreshPalette(), candleScheme))
  }, [theme, candleScheme])

  // Session shading. Daily and weekly bars are too coarse for intraday sessions.
  useEffect(() => {
    const intraday = isIntraday(timeframe)
    chartRef.current?.overrideOverlay({
      id: SESSIONS_ID,
      extendData: { london: london && intraday, newyork: newyork && intraday } satisfies SessionsExtendData,
    })
  }, [london, newyork, timeframe, dataVersion])

  // Day high/low markers: demonstrates the marker layer with facts from the loaded bars.
  useEffect(() => {
    const chart = chartRef.current
    if (!chart) return
    chart.removeOverlay({ groupId: MARKERS_GROUP })
    if (!dayMarkers || !isIntraday(timeframe)) return
    const formatter = new Intl.DateTimeFormat('en-CA', { timeZone: DISPLAY_TIME_ZONE })
    const days = new Map<string, { high: KLineData; low: KLineData }>()
    for (const bar of chart.getDataList()) {
      const day = formatter.format(bar.timestamp)
      const entry = days.get(day)
      if (!entry) days.set(day, { high: bar, low: bar })
      else {
        if (bar.high > entry.high.high) entry.high = bar
        if (bar.low < entry.low.low) entry.low = bar
      }
    }
    for (const { high, low } of days.values()) {
      chart.createOverlay([
        {
          name: OVERLAY.marker,
          groupId: MARKERS_GROUP,
          lock: true,
          points: [{ timestamp: high.timestamp, value: high.high }],
          extendData: { text: '日高', position: 'above' } satisfies MarkerExtendData,
        },
        {
          name: OVERLAY.marker,
          groupId: MARKERS_GROUP,
          lock: true,
          points: [{ timestamp: low.timestamp, value: low.low }],
          extendData: { text: '日低', position: 'below' } satisfies MarkerExtendData,
        },
      ])
    }
  }, [dayMarkers, timeframe, dataVersion])

  // Keep chart overlays equal to the drawings stored for this chart.
  useEffect(() => {
    const chart = chartRef.current
    if (!chart) return
    const store = useDrawings.getState()
    const mine = drawings.filter((d) => d.chartId === chartId && d.symbol === instrument.symbol)
    const existing = new Set(chart.getOverlays({ groupId: DRAWINGS_GROUP }).map((o) => o.id))
    for (const drawing of mine) {
      if (existing.has(drawing.id)) {
        chart.overrideOverlay({ id: drawing.id, points: drawing.points, visible: !hidden })
      } else {
        chart.createOverlay({
          name: drawing.overlay,
          id: drawing.id,
          groupId: DRAWINGS_GROUP,
          points: drawing.points,
          visible: !hidden,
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
        onDeselected: (event: OverlayEvent<unknown>) => {
          if (useDrawings.getState().selectedId === event.overlay.id) store.select(null)
        },
        // The library deletes on right-click by default; deletion must go through history.
        onRightClick: (event: OverlayEvent<unknown>) => event.preventDefault?.(),
      }
    }
  }, [drawings, hidden, chartId, instrument.symbol, dataVersion])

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
      onDeselected: () => {
        if (useDrawings.getState().selectedId === id) store.select(null)
      },
      onRightClick: (event) => event.preventDefault?.(),
    })
  }, [activeTool, chartId, instrument.symbol])

  return (
    <div className="relative size-full min-h-0">
      <div
        ref={containerRef}
        className="size-full"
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
          這個資料集在 {timeframe} 沒有 K 線。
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
