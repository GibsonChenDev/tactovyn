import { LocateFixed, Maximize2, Minimize2 } from 'lucide-react'
import type { ChartRange } from '@/features/chart/chartRange'
import type { ChartId } from '@/features/chart/drawings'
import { resetChartView } from '@/features/chart/chartRegistry'
import { KChart } from '@/features/chart/KChart'
import { TIMEFRAMES, type Timeframe } from '@/features/chart/timeframes'
import type { StructureLayer } from '@/features/strategy/structureLayer'
import type { TradeLayer } from '@/features/trading/tradeLayer'
import type { Instrument } from '@/shared/api/client'
import { cn } from '@/shared/lib/cn'
import { IconButton } from '@/shared/ui/IconButton'
import { Tooltip } from '@/shared/ui/Tooltip'
import { useWorkspace } from './workspaceStore'

const ROLE: Record<ChartId, string> = { anchor: '主週期', confirm: '次週期' }

interface ChartPaneProps {
  chartId: ChartId
  sessionId: string
  cursorUtcMs: number
  instrument: Instrument
  /** Timeframe on screen. Changing it never changes the strategy's timeframe. */
  timeframe: Timeframe
  onTimeframeChange: (timeframe: Timeframe) => void
  /** The user clicked or focused something in this pane. */
  onLook: () => void
  /** Timeframe the strategy uses for this role, fixed when the session was created. */
  strategyTimeframe: Timeframe
  /** The strategy reads one timeframe only, so both charts start on it and neither is "secondary". */
  singleTimeframe: boolean
  /** The strategy shows a structure of its own on every timeframe. */
  anyTimeframe: boolean
  hidden: boolean
  /** In narrow layouts only one chart fits; maximise is then implied and not offered. */
  canMaximize: boolean
  tradeLayer: TradeLayer
  structureLayer: StructureLayer
  onRangeChange: (chartId: ChartId, range: ChartRange | null) => void
}

export function ChartPane(props: ChartPaneProps) {
  const { chartId, sessionId, cursorUtcMs, instrument, timeframe, onTimeframeChange, onLook, strategyTimeframe, singleTimeframe, anyTimeframe, hidden, canMaximize, tradeLayer, structureLayer, onRangeChange } = props
  const role = singleTimeframe ? '週期' : ROLE[chartId]
  const london = useWorkspace((s) => s.london)
  const newyork = useWorkspace((s) => s.newyork)
  const syncCrosshair = useWorkspace((s) => s.syncCrosshair)
  const candleScheme = useWorkspace((s) => s.candleScheme)
  const maximized = useWorkspace((s) => s.maximized)
  const setMaximized = useWorkspace((s) => s.setMaximized)
  const viewingOther = timeframe !== strategyTimeframe

  return (
    <section
      aria-label={`${ROLE[chartId]}圖表`}
      className={cn('@container flex min-w-0 flex-1 flex-col bg-bg', hidden && 'hidden')}
      data-testid={`pane-${chartId}`}
      onPointerDownCapture={onLook}
      onFocusCapture={onLook}
    >
      <header className="flex h-9 shrink-0 items-center gap-2 border-b border-border px-2">
        <span className="text-[13px] font-semibold text-text">{instrument.symbol}</span>
        <Tooltip
          label={
            anyTimeframe
              ? `建立回測時選的週期是 ${strategyTimeframe}。切換到其他週期，圖上會顯示那個週期自己的策略結構。`
              : `策略的${role}固定為 ${strategyTimeframe}，建立回測時決定。切換下方週期只改變查看的圖表。`
          }
        >
          <span
            tabIndex={0}
            data-testid={`strategy-tf-${chartId}`}
            className="tabular hidden shrink-0 rounded-sm bg-elevated px-1.5 py-px text-[11px] whitespace-nowrap text-muted @[520px]:inline"
          >
            策略{role} {strategyTimeframe}
          </span>
        </Tooltip>
        <div role="radiogroup" aria-label="查看的 K 線週期" className="ml-1 flex items-center">
          {TIMEFRAMES.map((tf) => (
            <button
              key={tf}
              type="button"
              role="radio"
              aria-checked={tf === timeframe}
              aria-label={tf === strategyTimeframe ? `${tf}（策略${role}）` : tf}
              onClick={() => onTimeframeChange(tf)}
              data-testid={`tf-${chartId}-${tf}`}
              className={cn(
                'tabular relative h-6 rounded-sm px-1.5 text-xs text-muted transition-colors duration-150 hover:bg-hover hover:text-text',
                tf === timeframe && 'bg-accent-soft font-medium text-accent hover:bg-accent-soft hover:text-accent',
              )}
            >
              {tf}
              {tf === strategyTimeframe ? (
                <span aria-hidden="true" className="absolute inset-x-1.5 -bottom-px h-0.5 rounded-full bg-accent" />
              ) : null}
            </button>
          ))}
        </div>
        {viewingOther ? (
          <button
            type="button"
            onClick={() => onTimeframeChange(strategyTimeframe)}
            data-testid={`viewing-other-${chartId}`}
            className="hidden h-6 shrink-0 items-center rounded-sm border border-border px-1.5 text-[11px] whitespace-nowrap text-muted hover:bg-hover hover:text-text xl:inline-flex"
          >
            {/* Without the first part when it would push "back to the newest bar" out of the pane. */}
            {anyTimeframe ? null : <span className="hidden @[620px]:inline">僅查看 {timeframe} ·&nbsp;</span>}
            回到 {strategyTimeframe}
          </button>
        ) : null}
        <div className="ml-auto flex items-center">
          <IconButton label="回到最新 K 線" className="size-7" onClick={() => resetChartView(chartId)}>
            <LocateFixed size={15} />
          </IconButton>
          {canMaximize ? (
            <IconButton
              label={maximized === chartId ? '還原雙圖' : '最大化'}
              className="size-7"
              onClick={() => setMaximized(maximized === chartId ? null : chartId)}
              data-testid={`maximize-${chartId}`}
            >
              {maximized === chartId ? <Minimize2 size={15} /> : <Maximize2 size={15} />}
            </IconButton>
          ) : null}
        </div>
      </header>
      <div className="min-h-0 flex-1">
        <KChart
          chartId={chartId}
          sessionId={sessionId}
          cursorUtcMs={cursorUtcMs}
          instrument={instrument}
          timeframe={timeframe}
          london={london}
          newyork={newyork}
          syncCrosshair={syncCrosshair}
          candleScheme={candleScheme}
          tradeLayer={tradeLayer}
          structureLayer={structureLayer}
          onRangeChange={onRangeChange}
        />
      </div>
    </section>
  )
}
