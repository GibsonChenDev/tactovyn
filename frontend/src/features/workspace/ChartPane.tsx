import { LocateFixed, Maximize2, Minimize2 } from 'lucide-react'
import type { ChartId } from '@/features/chart/drawings'
import { resetChartView } from '@/features/chart/chartRegistry'
import { KChart } from '@/features/chart/KChart'
import { TIMEFRAMES } from '@/features/chart/timeframes'
import type { Dataset, Instrument } from '@/shared/api/client'
import { cn } from '@/shared/lib/cn'
import { IconButton } from '@/shared/ui/IconButton'
import { useWorkspace } from './workspaceStore'

const ROLE: Record<ChartId, string> = { anchor: '主週期', confirm: '次週期' }

interface ChartPaneProps {
  chartId: ChartId
  dataset: Dataset
  instrument: Instrument
  hidden: boolean
  /** In narrow layouts only one chart fits; maximise is then implied and not offered. */
  canMaximize: boolean
}

export function ChartPane({ chartId, dataset, instrument, hidden, canMaximize }: ChartPaneProps) {
  const timeframe = useWorkspace((s) => s.timeframes[chartId])
  const setTimeframe = useWorkspace((s) => s.setTimeframe)
  const london = useWorkspace((s) => s.london)
  const newyork = useWorkspace((s) => s.newyork)
  const dayMarkers = useWorkspace((s) => s.dayMarkers)
  const syncCrosshair = useWorkspace((s) => s.syncCrosshair)
  const candleScheme = useWorkspace((s) => s.candleScheme)
  const maximized = useWorkspace((s) => s.maximized)
  const setMaximized = useWorkspace((s) => s.setMaximized)

  return (
    <section
      aria-label={`${ROLE[chartId]}圖表`}
      className={cn('flex min-w-0 flex-1 flex-col bg-bg', hidden && 'hidden')}
      data-testid={`pane-${chartId}`}
    >
      <header className="flex h-9 shrink-0 items-center gap-2 border-b border-border px-2">
        <span className="text-[13px] font-semibold text-text">{instrument.symbol}</span>
        <span className="rounded-sm bg-elevated px-1.5 py-px text-[11px] text-muted">{ROLE[chartId]}</span>
        <div role="radiogroup" aria-label="K 線週期" className="ml-1 flex items-center">
          {TIMEFRAMES.map((tf) => (
            <button
              key={tf}
              type="button"
              role="radio"
              aria-checked={tf === timeframe}
              onClick={() => setTimeframe(chartId, tf)}
              data-testid={`tf-${chartId}-${tf}`}
              className={cn(
                'tabular h-6 rounded-sm px-1.5 text-xs text-muted transition-colors duration-150 hover:bg-hover hover:text-text',
                tf === timeframe && 'bg-accent-soft font-medium text-accent hover:bg-accent-soft hover:text-accent',
              )}
            >
              {tf}
            </button>
          ))}
        </div>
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
          dataset={dataset}
          instrument={instrument}
          timeframe={timeframe}
          london={london}
          newyork={newyork}
          dayMarkers={dayMarkers}
          syncCrosshair={syncCrosshair}
          candleScheme={candleScheme}
        />
      </div>
    </section>
  )
}
