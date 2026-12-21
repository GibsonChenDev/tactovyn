import type { Dataset, MonthSpan } from '@/shared/api/client'
import { cn } from '@/shared/lib/cn'
import { axisFor, periodSegment, spanSegments, storedMonths, storedSegments, yearTicks, type Segment } from './availability'

interface DataTimelineProps {
  symbol: string
  /** Months Exness has for the chosen symbol. */
  spans: MonthSpan[]
  /** Spans of every symbol: they set the axis, so it does not move when the symbol changes. */
  allSpans: MonthSpan[]
  datasets: Dataset[]
  startDate: string
  endDate: string
  /** The chosen period cannot be used as it is. */
  invalid: boolean
}

const percent = (value: number) => `${(value * 100).toFixed(3)}%`
const place = (segment: Segment) => ({ left: percent(segment.left), width: percent(segment.width) })

/** One bar that answers "which dates can I backtest for this symbol": where Exness has data,
 * which of it is already on this computer, where it has none, and the period now chosen. */
export function DataTimeline({ symbol, spans, allSpans, datasets, startDate, endDate, invalid }: DataTimelineProps) {
  const axis = axisFor(allSpans)
  if (!axis) return null
  const stored = storedMonths(datasets, symbol)
  const period = periodSegment(axis, startDate, endDate)
  return (
    <div className="mt-2" data-testid="data-timeline" role="img" aria-label={`${symbol} 可回測的期間：${spans.map((s) => `${s.first} 至 ${s.last}`).join('、') || '沒有'}`}>
      <div className="no-data-hatch relative h-3 rounded-sm border border-border">
        {spanSegments(axis, spans).map((segment) => (
          <div key={`a-${segment.left}`} className="absolute inset-y-0 bg-accent/50" style={place(segment)} data-testid="timeline-available" />
        ))}
        {storedSegments(axis, stored).map((segment) => (
          <div key={`s-${segment.left}`} className="absolute inset-y-0 bg-accent ring-1 ring-accent" style={place(segment)} data-testid="timeline-stored" />
        ))}
        {period ? (
          <div
            className={cn('absolute -inset-y-1 min-w-[5px] rounded-[2px] border-2', invalid ? 'border-loss bg-loss/25' : 'border-text bg-text/15')}
            style={place(period)}
            data-testid="timeline-period"
            data-invalid={invalid}
          />
        ) : null}
      </div>
      <div className="tabular relative mt-1 h-3.5 text-[10px] text-faint" aria-hidden="true">
        {yearTicks(axis).map((tick) => (
          <span key={tick.year} className="absolute border-l border-border pl-1 leading-[14px]" style={{ left: percent(tick.left) }}>
            {tick.year}
          </span>
        ))}
      </div>
      <ul className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] text-faint" aria-hidden="true">
        <Legend swatch="bg-accent/50">Exness 有資料</Legend>
        {stored.length ? <Legend swatch="bg-accent">已下載 {stored.length} 個月</Legend> : null}
        <Legend swatch="no-data-hatch border border-border">沒有資料</Legend>
        <Legend swatch={cn('border-2', invalid ? 'border-loss' : 'border-text')}>選擇的期間</Legend>
      </ul>
    </div>
  )
}

function Legend({ swatch, children }: { swatch: string; children: React.ReactNode }) {
  return (
    <li className="flex items-center gap-1">
      <span className={cn('inline-block h-2 w-3 rounded-[2px]', swatch)} />
      {children}
    </li>
  )
}
