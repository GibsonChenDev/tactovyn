import * as Popover from '@radix-ui/react-popover'
import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, ChartNoAxesCombined, Moon, ReceiptText, Sun, TriangleAlert, X } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { AutoRunBar } from '@/features/auto/AutoRunBar'
import { useAutoJob } from '@/features/auto/useAutoJob'
import type { ChartRange, ChartRanges } from '@/features/chart/chartRange'
import { locateOnCharts } from '@/features/chart/chartRegistry'
import { REPEATING_TOOLS, useDrawings, type ChartId } from '@/features/chart/drawings'
import { ChartBackgroundButton } from '@/features/chart/ChartBackgroundDialog'
import { FibSettingsDialog } from '@/features/chart/FibSettingsDialog'
import { currentPath, undoDrawing } from '@/features/chart/openPaths'
import { TextEditorDialog } from '@/features/chart/TextEditor'
import type { Timeframe } from '@/features/chart/timeframes'
import { ReplayControls } from '@/features/replay/ReplayControls'
import { useReplay, type Replay } from '@/features/replay/useReplay'
import { AccountBar } from '@/features/trading/AccountBar'
import { OrderTicket } from '@/features/trading/OrderTicket'
import { anyMarkShown, useMarks } from '@/features/strategy/marks'
import { MarkToggles } from '@/features/strategy/MarkToggles'
import { useChartStructure } from '@/features/strategy/useChartStructure'
import { useStrategyState } from '@/features/strategy/useStrategyState'
import { buildTradeLayer, EMPTY_LAYER } from '@/features/trading/tradeLayer'
import { TradingPanel } from '@/features/trading/TradingPanel'
import { useTradingUi } from '@/features/trading/tradingStore'
import { useTrading } from '@/features/trading/useTrading'
import { MODE_LABEL, isSingleTimeframe, noticeText, stateLabel, strategyLabel } from '@/features/sessions/labels'
import { api, ApiError, type BacktestSession, type Dataset, type Instrument, type Strategy } from '@/shared/api/client'
import { cn } from '@/shared/lib/cn'
import { DISPLAY_TIME_ZONE_LABEL, formatDate, formatDateTime } from '@/shared/lib/time'
import { useTheme } from '@/shared/theme/theme'
import { DataBadge, ProvisionalBadge } from '@/shared/ui/Badges'
import { Button } from '@/shared/ui/Button'
import { CandleSchemeSwitch } from '@/shared/ui/CandleSchemeSwitch'
import { IconButton } from '@/shared/ui/IconButton'
import { LogoMark } from '@/shared/ui/Logo'
import { PageState } from '@/shared/ui/PageState'
import { Segmented } from '@/shared/ui/Segmented'
import { ToggleChip } from '@/shared/ui/ToggleChip'
import { ChartPane } from './ChartPane'
import { DataWaiting } from './DataWaiting'
import { useDrawingPersistence, type SaveState } from './useDrawingPersistence'
import { ToolRail } from './ToolRail'
import { TOOL_BY_SHORTCUT, TOOLS } from './tools'
import { TICKET_DOCK_MIN_WIDTH, TICKET_WIDTH, useWorkspace } from './workspaceStore'

/** Below this width two professional charts do not fit; show one at a time (spec 05 §5). */
const DUAL_CHART_MIN_WIDTH = 1100
/** With the order ticket docked, the two charts still need this much room between them. */
const DUAL_CHART_MIN_ROOM = 940

function useViewportWidth(): number {
  const [width, setWidth] = useState(() => window.innerWidth)
  useEffect(() => {
    const onResize = () => setWidth(window.innerWidth)
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [])
  return width
}

function useWorkspaceShortcuts(replay: Replay) {
  const replayRef = useRef(replay)
  useEffect(() => {
    replayRef.current = replay
  })
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null
      const typing = target?.closest('input, textarea, select, [contenteditable="true"]')
      if (document.querySelector('[role="dialog"]')) return
      const store = useDrawings.getState()
      if (event.key === 'Escape') {
        // One thing at a time, the most recent first; also from inside the order ticket's fields.
        const ui = useTradingUi.getState()
        if (ui.pricePick) ui.cancelPricePick()
        else if (store.activeTool !== 'cursor') store.setTool('cursor')
        else ui.undoPick()
        return
      }
      if (typing) return
      const mod = event.metaKey || event.ctrlKey
      const key = event.key.toLowerCase()
      if (mod && key === 'z') {
        event.preventDefault()
        if (event.shiftKey) store.redo()
        else undoDrawing()
      } else if (mod && key === 'y') {
        event.preventDefault()
        store.redo()
      } else if (event.key === ' ') {
        // Space always means play/pause here, even right after clicking a toolbar button
        // (which leaves focus on it); Enter still activates the focused button.
        event.preventDefault()
        if (replayRef.current.playing) replayRef.current.pause()
        else replayRef.current.play()
      } else if (event.key === 'ArrowRight' && !mod && !event.altKey) {
        event.preventDefault()
        replayRef.current.step()
      } else if (event.key === 'Enter' && currentPath()) {
        event.preventDefault()
        currentPath()?.finish()
      } else if (event.key === 'Backspace' && currentPath()) {
        event.preventDefault()
        undoDrawing()
      } else if ((event.key === 'Delete' || event.key === 'Backspace') && store.selectedId) {
        event.preventDefault()
        store.remove(store.selectedId)
      } else if (!mod && !event.altKey) {
        const tool = TOOL_BY_SHORTCUT.get(key)
        if (tool) store.setTool(tool)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])
}

/** Route `/sessions/:sessionId`: loads the session, then shows its workspace. */
export function WorkspacePage() {
  const { sessionId = '' } = useParams()
  const session = useQuery({
    queryKey: ['session', sessionId],
    queryFn: () => api.session(sessionId),
    staleTime: 0,
    retry: (failures, error) => !(error instanceof ApiError && error.status === 404) && failures < 1,
    // Until every month of its data has arrived the page shows the download instead.
    refetchInterval: (query) => (query.state.data && query.state.data.data.state === 'PENDING' ? 1500 : false),
  })
  const instruments = useQuery({ queryKey: ['instruments'], queryFn: api.instruments })
  const datasets = useQuery({ queryKey: ['datasets'], queryFn: api.datasets })
  const strategies = useQuery({ queryKey: ['strategies'], queryFn: api.strategies })

  const backToList = (
    <Link to="/" className="text-[13px] text-accent hover:underline">
      回到回測列表
    </Link>
  )
  const missing = session.error instanceof ApiError && session.error.status === 404
  if (missing) {
    return (
      <div className="flex h-full flex-col" data-testid="workspace-error">
        <PageState title="找不到這個回測" body="它可能已不存在，或不屬於目前的帳號。" action={backToList} />
      </div>
    )
  }
  const failed = [session, instruments].filter((q) => q.isError && !q.data)
  if (failed.length) {
    return (
      <div className="flex h-full flex-col" data-testid="workspace-error">
        <PageState
          title="無法載入回測"
          body={failed[0]?.error?.message}
          action={
            <div className="flex items-center gap-4">
              <Button
                onClick={() => {
                  // Everything this page needs, so one retry is enough after an outage.
                  for (const query of [session, instruments, datasets, strategies]) {
                    if (query.isError) void query.refetch()
                  }
                }}
              >
                重試
              </Button>
              {backToList}
            </div>
          }
        />
      </div>
    )
  }
  if (!session.data || !instruments.data) {
    return (
      <div className="flex h-full flex-col">
        <PageState title="載入回測中…" />
      </div>
    )
  }
  if (session.data.data.state !== 'READY') {
    return <DataWaiting session={session.data} />
  }
  const instrument = instruments.data.find((i) => i.symbol === session.data.symbol)
  if (!instrument) {
    return (
      <div className="flex h-full flex-col">
        <PageState title={`不支援的商品 ${session.data.symbol}`} action={backToList} />
      </div>
    )
  }
  return (
    <Workspace
      key={session.data.id}
      session={session.data}
      instrument={instrument}
      dataset={datasets.data?.find((d) => d.id === session.data.dataset_id)}
      strategies={strategies.data}
    />
  )
}

interface WorkspaceProps {
  session: BacktestSession
  instrument: Instrument
  /** Undefined while loading, or when the dataset is no longer installed. */
  dataset: Dataset | undefined
  strategies: Strategy[] | undefined
}

function Workspace({ session, instrument, dataset, strategies }: WorkspaceProps) {
  const config = session.config
  const width = useViewportWidth()
  const theme = useTheme((s) => s.theme)
  const toggleTheme = useTheme((s) => s.toggle)
  const london = useWorkspace((s) => s.london)
  const newyork = useWorkspace((s) => s.newyork)
  const syncCrosshair = useWorkspace((s) => s.syncCrosshair)
  const toggle = useWorkspace((s) => s.toggle)
  const candleScheme = useWorkspace((s) => s.candleScheme)
  const setCandleScheme = useWorkspace((s) => s.setCandleScheme)
  const maximized = useWorkspace((s) => s.maximized)
  const setMaximized = useWorkspace((s) => s.setMaximized)
  const activeTool = useDrawings((s) => s.activeTool)
  const drawings = useDrawingPersistence(session.id)
  // Opened from a report row: bring that moment into view.
  const [searchParams] = useSearchParams()
  const locateAt = Number(searchParams.get('at'))
  useEffect(() => {
    if (Number.isFinite(locateAt) && locateAt > 0) locateOnCharts(locateAt)
  }, [locateAt])

  const strategyTimeframes: Record<ChartId, Timeframe> = {
    anchor: config.anchor_timeframe as Timeframe,
    confirm: config.confirm_timeframe as Timeframe,
  }
  // What each chart shows. Starts at the strategy's timeframes; changing it is view-only.
  const [viewing, setViewing] = useState(strategyTimeframes)
  // The chart last touched: the list under the charts follows its timeframe.
  const [lookedAt, setLookedAt] = useState<ChartId>('anchor')
  const replay = useReplay(session, [viewing.anchor, viewing.confirm])
  useWorkspaceShortcuts(replay)
  const manual = session.mode === 'MANUAL'
  const trading = useTrading(session, replay)
  const autoRun = useAutoJob(session)
  const intents = useQuery({
    queryKey: ['intents', session.id],
    queryFn: () => api.intents(session.id),
    enabled: session.mode === 'AUTO' && session.state === 'COMPLETED',
    staleTime: Infinity,
  })
  // An automatic backtest shows its account and trades once it has a result.
  const showAccount = manual || session.state === 'COMPLETED'
  const ticketOpen = useWorkspace((s) => s.ticketOpen)
  const panelOpen = useWorkspace((s) => s.panelOpen)
  const setPanelOpen = useWorkspace((s) => s.setPanelOpen)
  const ticketDocked = width >= TICKET_DOCK_MIN_WIDTH
  const ticketRoom = manual && ticketOpen && ticketDocked ? TICKET_WIDTH : 0
  const dual = width >= DUAL_CHART_MIN_WIDTH && width - ticketRoom >= DUAL_CHART_MIN_ROOM
  const pricePick = useTradingUi((s) => s.pricePick)
  const picked = useTradingUi((s) => s.picked)
  const draftLines = useTradingUi((s) => s.draftLines)
  const selectedTradeId = useTradingUi((s) => s.selectedTradeId)
  const canCancelOrders = manual && session.state !== 'COMPLETED'
  const tradeLayer = useMemo(
    () =>
      showAccount
        ? buildTradeLayer(trading.data, draftLines, selectedTradeId, canCancelOrders ? useTradingUi.getState().askCancelOrder : undefined)
        : EMPTY_LAYER,
    [showAccount, trading.data, draftLines, selectedTradeId, canCancelOrders],
  )
  const strategyState = useStrategyState(session.id)
  // A strategy that only describes structure has marks to choose from; one that trades has a single switch.
  const choosesMarks = isSingleTimeframe(config)
  const markChoice = useMarks((s) => s.choice)
  const marks = choosesMarks ? markChoice : undefined
  const structureOn = useWorkspace((s) => s.structure)
  const showStructure = marks ? anyMarkShown(marks) : structureOn
  // The stretch of time each chart shows, so its structure is drawn there and nowhere else.
  const [ranges, setRanges] = useState<ChartRanges>({ anchor: null, confirm: null })
  const onRangeChange = useCallback((chartId: ChartId, range: ChartRange | null) => setRanges((r) => ({ ...r, [chartId]: range })), [])
  const structureLayers = {
    anchor: useChartStructure(session.id, strategyState.data, viewing.anchor, ranges.anchor, showStructure, marks),
    confirm: useChartStructure(session.id, strategyState.data, viewing.confirm, ranges.confirm, showStructure, marks),
  }
  // Picking a price and drawing both use chart clicks; only one can be armed.
  useEffect(() => {
    if (pricePick) useDrawings.getState().setTool('cursor')
  }, [pricePick])
  useEffect(() => {
    if (activeTool !== 'cursor') useTradingUi.getState().cancelPricePick()
  }, [activeTool])
  // Esc takes back a picked price only right after picking it, not once the user has moved on.
  useEffect(() => useTradingUi.getState().forgetPick(), [activeTool, session.cursor_utc_ms])
  useEffect(
    () => () => useTradingUi.setState({ pricePick: null, picked: null, draftLines: [], cancelOrderId: null, selectedTradeId: null }),
    [],
  )

  const visible: ChartId | null = dual ? maximized : (maximized ?? 'anchor')
  const tool = TOOLS.find((t) => t.id === activeTool)
  // The data badge already says "synthetic"; the list is for conditions it does not cover.
  const notices = session.notices.filter((n) => n.code !== 'SYNTHETIC_DATA')
  const datasetMissing = session.notices.some((n) => n.code === 'DATASET_MISSING')

  return (
    <div className="flex h-full flex-col" data-testid="workspace" data-session-id={session.id}>
      <header className="flex h-12 shrink-0 items-center gap-2.5 border-b border-border bg-surface px-3">
        <Link
          to="/"
          aria-label="回到回測列表"
          data-testid="back-to-list"
          className="flex h-8 shrink-0 items-center gap-2 rounded-md pr-2 pl-1.5 text-[13px] text-muted transition-colors duration-150 hover:bg-hover hover:text-text"
        >
          <ArrowLeft size={16} />
          <LogoMark size={18} />
          <span className="hidden lg:inline">回測</span>
        </Link>
        <div className="h-5 w-px shrink-0 bg-border" />
        <h1 className="min-w-0 truncate text-[14px] font-semibold text-text" title={session.name} data-testid="session-name">
          {session.name}
        </h1>
        <span className="shrink-0 text-[13px] font-medium text-text">{session.symbol}</span>
        <span className="shrink-0 rounded-sm bg-elevated px-1.5 py-0.5 text-[11px] whitespace-nowrap text-muted" data-testid="session-mode">
          {MODE_LABEL[session.mode]}
        </span>
        <span className="tabular hidden shrink-0 text-xs whitespace-nowrap text-muted md:inline" data-testid="session-strategy">
          {strategyLabel(config, strategies)}
        </span>
        {config.strategy_status === 'PROVISIONAL' ? <ProvisionalBadge /> : null}
        {dataset ? <DataBadge dataset={dataset} /> : null}
        {notices.length ? <Notices session={session} /> : null}
        <div className="ml-auto flex shrink-0 items-center gap-1">
          {session.mode === 'MANUAL' || session.state === 'COMPLETED' ? (
            <Link
              to={`/sessions/${session.id}/report`}
              data-testid="open-report"
              className="flex h-8 items-center gap-1.5 rounded-md border border-border-strong px-2.5 text-xs whitespace-nowrap text-text transition-colors duration-150 hover:bg-hover"
            >
              <ChartNoAxesCombined size={15} />
              報表
            </Link>
          ) : null}
          <IconButton label={theme === 'dark' ? '切換為淺色主題' : '切換為深色主題'} onClick={toggleTheme} data-testid="theme-toggle">
            {theme === 'dark' ? <Sun size={17} /> : <Moon size={17} />}
          </IconButton>
        </div>
      </header>

      <div className="flex h-10 shrink-0 items-center gap-1 overflow-hidden border-b border-border bg-surface px-2">
        {session.mode === 'MANUAL' ? (
          <ReplayControls session={session} replay={replay} />
        ) : (
          <div className="tabular flex shrink-0 items-center gap-2 px-1 text-xs whitespace-nowrap" data-testid="replay-position">
            <span className="text-faint">{session.state === 'COMPLETED' ? '迄點' : '起點'}</span>
            <span className="font-medium text-text">{formatDateTime(session.cursor_utc_ms)}</span>
            <span className="rounded-sm bg-elevated px-1.5 py-0.5 text-[11px] text-muted" data-testid="auto-session-state">
              {stateLabel(session.state)}
            </span>
          </div>
        )}
        <div className="mx-1 h-4 w-px shrink-0 bg-border" />
        <ToggleChip pressed={london} onPressedChange={() => toggle('london')} color="var(--london)"
          hint="倫敦時段：倫敦當地時間 08:00–17:00（自動換算夏令時間）。1m 到 4H 的圖表會顯示，日線與週線不顯示。"
          data-testid="toggle-london"
        >
          London
        </ToggleChip>
        <ToggleChip pressed={newyork} onPressedChange={() => toggle('newyork')} color="var(--newyork)"
          hint="紐約時段：紐約當地時間 08:00–17:00（自動換算夏令時間）。1m 到 4H 的圖表會顯示，日線與週線不顯示。"
          data-testid="toggle-newyork"
        >
          New York
        </ToggleChip>
        <div className="mx-1 h-4 w-px shrink-0 bg-border" />
        {dual ? (
          <ToggleChip pressed={syncCrosshair} onPressedChange={() => toggle('syncCrosshair')} data-testid="toggle-sync">
            十字線同步
          </ToggleChip>
        ) : null}
        {choosesMarks ? (
          <MarkToggles />
        ) : (
          <ToggleChip pressed={structureOn} onPressedChange={() => toggle('structure')} color="var(--accent)" data-testid="toggle-structure">
            策略結構
          </ToggleChip>
        )}
        {!dual ? (
          <Segmented
            label="顯示的圖表"
            className="ml-1"
            value={visible ?? 'anchor'}
            onChange={setMaximized}
            options={[
              { value: 'anchor', label: '主週期', testId: 'show-anchor' },
              { value: 'confirm', label: '次週期', testId: 'show-confirm' },
            ]}
          />
        ) : null}
        <div className="mx-1 hidden h-4 w-px shrink-0 bg-border xl:block" />
        <div className="hidden shrink-0 items-center gap-1.5 xl:flex">
          <CandleSchemeSwitch value={candleScheme} onChange={setCandleScheme} />
          <ChartBackgroundButton />
        </div>
        <span aria-live="polite" className="ml-3 min-w-0 flex-1 truncate text-xs text-accent" data-testid="tool-hint">
          {pricePick
            ? `點圖表選${pricePick.label}　Esc 取消`
            : tool && tool.id !== 'cursor'
              ? `${tool.label}：${tool.hint ?? ''}　Esc ${REPEATING_TOOLS.has(tool.id) ? '離開' : '取消'}`
              : picked
                ? `${picked.label}已填入　Esc 退回`
                : ''}
        </span>
        {manual && !datasetMissing ? (
          <Button
            size="sm"
            variant={ticketOpen ? 'secondary' : 'primary'}
            className="ml-auto"
            aria-pressed={ticketOpen}
            onClick={() => toggle('ticketOpen')}
            data-testid="toggle-ticket"
          >
            <ReceiptText size={14} />
            下單
          </Button>
        ) : null}
      </div>

      {session.mode === 'AUTO' && !datasetMissing ? <AutoRunBar session={session} run={autoRun} /> : null}

      <div className="relative flex min-h-0 flex-1">
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="flex min-h-0 flex-1">
            <ToolRail />
            <FibSettingsDialog />
            <TextEditorDialog />
            <main className="flex min-w-0 flex-1">
              {datasetMissing ? (
                <PageState
                  title="這個回測的行情資料不在這台電腦上"
                  body={`需要資料集 ${config.dataset_id}。重新下載並匯入相同期間的資料後，重新啟動程式即可繼續。`}
                />
              ) : (
                <>
                  {(['anchor', 'confirm'] as const).map((chartId) => (
                    <ChartPaneSlot key={chartId} divider={chartId === 'confirm' && visible === null}>
                      <ChartPane
                        chartId={chartId}
                        sessionId={session.id}
                        cursorUtcMs={session.cursor_utc_ms}
                        instrument={instrument}
                        timeframe={viewing[chartId]}
                        onTimeframeChange={(timeframe) => setViewing((v) => ({ ...v, [chartId]: timeframe }))}
                        onLook={() => setLookedAt(chartId)}
                        strategyTimeframe={strategyTimeframes[chartId]}
                        singleTimeframe={isSingleTimeframe(config)}
                        anyTimeframe={strategyState.data?.any_timeframe ?? false}
                        hidden={visible !== null && visible !== chartId}
                        canMaximize={dual}
                        tradeLayer={tradeLayer}
                        structureLayer={structureLayers[chartId]}
                        onRangeChange={onRangeChange}
                      />
                    </ChartPaneSlot>
                  ))}
                </>
              )}
            </main>
          </div>
          {showAccount && !datasetMissing ? (
            <>
            <AccountBar account={trading.data?.account} />
            <TradingPanel
              trading={trading}
              strategy={strategyState.data}
              strategyError={strategyState.error}
              viewing={{ sessionId: session.id, timeframe: viewing[visible ?? lookedAt] }}
              intents={session.mode === 'AUTO' ? intents.data : undefined}
              open={panelOpen}
              onOpenChange={setPanelOpen}
              onLocate={locateOnCharts}
              completed={session.state === 'COMPLETED'}
            />
            </>
          ) : null}
        </div>
        {manual && !datasetMissing && ticketOpen ? (
          <aside
            aria-label="模擬下單"
            className={cn(
              'w-[300px] shrink-0 border-l border-border bg-surface',
              !ticketDocked && 'absolute inset-y-0 right-0 z-20 shadow-pop',
            )}
            data-testid="ticket-panel"
            data-docked={ticketDocked}
          >
            {!ticketDocked ? (
              <IconButton label="關閉下單面板" className="absolute top-0.5 right-1 z-10 size-8" onClick={() => toggle('ticketOpen')}>
                <X size={15} />
              </IconButton>
            ) : null}
            <OrderTicket session={session} instrument={instrument} trading={trading} floating={!ticketDocked} />
          </aside>
        ) : null}
      </div>

      <footer className="tabular flex h-7 shrink-0 items-center gap-3 overflow-hidden border-t border-border bg-surface px-3 text-[11px] whitespace-nowrap text-muted">
        <span data-testid="session-period">
          期間 {config.start_date} – {config.end_date} · {DISPLAY_TIME_ZONE_LABEL}
        </span>
        {dataset ? (
          <>
            <span className="truncate text-faint" data-testid="dataset-label">
              資料集：{dataset.label}（{formatDate(dataset.first_tick_utc_ms)} – {formatDate(dataset.last_tick_utc_ms)}）
            </span>
            <span className="hidden text-faint lg:inline">K 線由 Bid 聚合</span>
          </>
        ) : null}
        <DrawingSaveStatus state={drawings.state} onRetry={drawings.retry} />
      </footer>
    </div>
  )
}

function ChartPaneSlot({ divider, children }: { divider: boolean; children: React.ReactNode }) {
  return (
    <>
      {divider ? <div className="w-px shrink-0 bg-border" /> : null}
      {children}
    </>
  )
}

const SAVE_TEXT: Record<SaveState, string> = {
  loading: '載入圖形中…',
  saved: '圖形已儲存',
  saving: '儲存圖形中…',
  'save-error': '圖形尚未儲存',
  'load-error': '圖形載入失敗，暫不儲存變更',
}

function DrawingSaveStatus({ state, onRetry }: { state: SaveState; onRetry: () => void }) {
  const failed = state === 'save-error' || state === 'load-error'
  return (
    <span className={cn('ml-auto flex shrink-0 items-center gap-2', failed ? 'text-warning' : 'text-faint')} data-testid="drawing-save" data-state={state} role="status">
      {SAVE_TEXT[state]}
      {failed ? (
        <button type="button" onClick={onRetry} className="underline hover:text-text">
          重試
        </button>
      ) : null}
    </span>
  )
}

function Notices({ session }: { session: BacktestSession }) {
  const notices = session.notices.filter((n) => n.code !== 'SYNTHETIC_DATA')
  return (
    <Popover.Root>
      <Popover.Trigger asChild>
        <button
          type="button"
          data-testid="session-notices"
          className="inline-flex h-6 shrink-0 items-center gap-1 rounded-sm border border-warning/40 px-1.5 text-[11px] whitespace-nowrap text-warning hover:bg-warning-soft"
        >
          <TriangleAlert size={12} />
          {notices.length} 項提醒
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          align="start"
          sideOffset={6}
          className="z-50 w-[min(380px,calc(100vw-24px))] rounded-lg border border-border-strong bg-surface p-3 shadow-pop"
        >
          <p className="text-xs font-medium text-text">資料提醒</p>
          <ul className="mt-2 flex flex-col gap-2">
            {notices.map((notice, index) => (
              <li key={`${notice.code}-${index}`} className="text-xs leading-relaxed text-muted">
                {noticeText(notice)}
              </li>
            ))}
          </ul>
          <p className="mt-2 text-[11px] text-faint">這些情況不會阻止回測，但會影響結果的解讀。</p>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}
