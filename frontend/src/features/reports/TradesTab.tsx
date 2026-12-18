import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Pencil } from 'lucide-react'
import { useMemo, useState } from 'react'
import { EXIT_LABEL, SIDE_LABEL } from '@/features/trading/labels'
import { formatMoney, formatSigned, formatSignedMoney, pnlClass } from '@/features/trading/format'
import { api, type Report, type ReportTrade } from '@/shared/api/client'
import { cn } from '@/shared/lib/cn'
import { formatDateTime } from '@/shared/lib/time'
import { controlClass } from '@/shared/ui/controlClass'
import { Card, Empty, Pager, SortHeader, td, th } from './parts'
import {
  filterTrades,
  formatDuration,
  nextSort,
  NO_TRADE_FILTERS,
  pageCount,
  pageOf,
  sortRows,
  type Sort,
  type TradeFilters,
  type TradeSortKey,
} from './reportView'

const PAGE_SIZE = 25
const select = cn(controlClass, 'h-8 w-auto min-w-[104px] text-xs')

function exitText(trade: ReportTrade): string {
  if (trade.state === 'OPEN_AT_BACKTEST_END') return '期末未平倉'
  if (trade.state === 'OPEN') return '持倉中'
  return trade.exit_reason ? EXIT_LABEL[trade.exit_reason] : '—'
}

interface TradesTabProps {
  report: Report
  /** Absent where there is no chart to show the trade on (the cloud service). */
  onLocate?: (utcMs: number) => void
  /** Notes are edited on the computer that ran the backtest. */
  readOnly?: boolean
}

export function TradesTab({ report, onLocate, readOnly = false }: TradesTabProps) {
  const [filters, setFilters] = useState<TradeFilters>(NO_TRADE_FILTERS)
  const [sort, setSort] = useState<Sort<TradeSortKey>>({ key: 'id', descending: false })
  const [page, setPage] = useState(0)
  const rows = useMemo(() => sortRows(filterTrades(report.trades, filters), sort), [report.trades, filters, sort])
  const pages = pageCount(rows.length, PAGE_SIZE)
  const current = Math.min(page, pages - 1)
  const setFilter = <K extends keyof TradeFilters>(key: K, value: TradeFilters[K]) => {
    setFilters((f) => ({ ...f, [key]: value }))
    setPage(0)
  }
  const onSort = (key: TradeSortKey) => {
    setSort((s) => nextSort(s, key))
    setPage(0)
  }
  const hasManualSource = report.trades.some((t) => t.source === 'AUTO')

  return (
    <Card
      title="交易明細"
      aside={
        <div className="flex flex-wrap items-center gap-2">
          <select aria-label="方向" className={select} value={filters.side} onChange={(e) => setFilter('side', e.target.value as TradeFilters['side'])} data-testid="trade-filter-side">
            <option value="">全部方向</option>
            <option value="BUY">買</option>
            <option value="SELL">賣</option>
          </select>
          <select aria-label="出場原因" className={select} value={filters.exit} onChange={(e) => setFilter('exit', e.target.value as TradeFilters['exit'])} data-testid="trade-filter-exit">
            <option value="">全部出場</option>
            <option value="TP">停利</option>
            <option value="SL">停損</option>
            <option value="MANUAL">手動平倉</option>
            <option value="OPEN">未完成</option>
          </select>
          <select aria-label="結果" className={select} value={filters.result} onChange={(e) => setFilter('result', e.target.value as TradeFilters['result'])} data-testid="trade-filter-result">
            <option value="">全部結果</option>
            <option value="WIN">獲利</option>
            <option value="LOSS">虧損</option>
          </select>
        </div>
      }
    >
      {report.trades.length === 0 ? (
        <Empty testId="trades-empty">這個回測沒有任何成交。</Empty>
      ) : rows.length === 0 ? (
        <Empty testId="trades-none-match">沒有符合篩選條件的交易。</Empty>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-[13px]" data-testid="report-trades">
            <thead>
              <tr className="border-b border-border">
                <SortHeader label="#" sortKey="id" sort={sort} onSort={onSort} align="left" />
                <th className={th}>方向</th>
                <th className={cn(th, 'text-right')}>手數</th>
                <SortHeader label="進場時間" sortKey="entry_ts_ms" sort={sort} onSort={onSort} align="left" />
                <th className={cn(th, 'text-right')}>進場</th>
                <th className={cn(th, 'text-right')}>停損</th>
                <th className={cn(th, 'text-right')}>停利</th>
                <SortHeader label="出場時間" sortKey="exit_ts_ms" sort={sort} onSort={onSort} align="left" />
                <th className={cn(th, 'text-right')}>出場</th>
                <th className={th}>出場原因</th>
                <th className={cn(th, 'text-right')}>初始風險</th>
                <SortHeader label="損益" sortKey="pnl" sort={sort} onSort={onSort} />
                <SortHeader label="R" sortKey="r_multiple" sort={sort} onSort={onSort} />
                <SortHeader label="pips" sortKey="pips" sort={sort} onSort={onSort} />
                <SortHeader label="持倉" sortKey="holding_ms" sort={sort} onSort={onSort} />
                <th className={cn(th, 'text-right')}>MFE／MAE</th>
                {hasManualSource ? <th className={th}>Setup</th> : null}
                <th className={cn(th, 'min-w-[180px]')}>備註</th>
              </tr>
            </thead>
            <tbody className="tabular">
              {pageOf(rows, current, PAGE_SIZE).map((trade) => (
                <tr
                  key={trade.id}
                  onClick={onLocate ? () => onLocate(trade.entry_ts_ms) : undefined}
                  title={onLocate ? '點一下，在圖表上查看這筆交易' : undefined}
                  data-testid="report-trade-row"
                  data-trade-id={trade.id}
                  className={cn('border-b border-border/60 last:border-b-0', onLocate && 'cursor-pointer hover:bg-hover')}
                >
                  <td className={cn(td, 'text-muted')}>{trade.id}</td>
                  <td className={cn(td, 'font-sans font-medium', trade.side === 'BUY' ? 'text-profit' : 'text-loss')}>{SIDE_LABEL[trade.side]}</td>
                  <td className={cn(td, 'text-right')}>{trade.lots}</td>
                  <td className={td}>{formatDateTime(trade.entry_ts_ms)}</td>
                  <td className={cn(td, 'text-right')}>{trade.entry_price}</td>
                  <td className={cn(td, 'text-right text-muted')}>{trade.sl_price}</td>
                  <td className={cn(td, 'text-right text-muted')}>{trade.tp_price}</td>
                  <td className={td}>{trade.exit_ts_ms ? formatDateTime(trade.exit_ts_ms) : '—'}</td>
                  <td className={cn(td, 'text-right')}>{trade.exit_price ?? '—'}</td>
                  <td className={cn(td, 'font-sans', trade.state === 'CLOSED' ? 'text-text' : 'text-warning')}>{exitText(trade)}</td>
                  <td className={cn(td, 'text-right')} title={trade.initial_risk === null ? '成交價已越過停損，初始風險無效' : undefined}>
                    {trade.initial_risk === null ? 'N/A' : formatMoney(trade.initial_risk)}
                  </td>
                  <td className={cn(td, 'text-right font-medium', pnlClass(trade.pnl))}>
                    {trade.pnl !== null ? (
                      formatSignedMoney(trade.pnl)
                    ) : trade.end_unrealized_pnl !== null ? (
                      <span className="font-normal text-faint" title="期末未平倉，這是未實現損益，不計入績效">
                        （{formatSignedMoney(trade.end_unrealized_pnl)}）
                      </span>
                    ) : (
                      '—'
                    )}
                  </td>
                  <td className={cn(td, 'text-right', pnlClass(trade.r_multiple))}>{trade.r_multiple === null ? '—' : formatSigned(trade.r_multiple, 'R')}</td>
                  <td className={cn(td, 'text-right', pnlClass(trade.pips))}>{trade.pips === null ? '—' : formatSigned(trade.pips)}</td>
                  <td className={cn(td, 'text-right font-sans text-muted')}>{formatDuration(trade.holding_ms)}</td>
                  <td className={cn(td, 'text-right text-muted')} title="持倉期間可成交價的最大有利／不利幅度（pips，含進場點差）">
                    {trade.mfe_pips}／{trade.mae_pips}
                  </td>
                  {hasManualSource ? (
                    <td className={cn(td, 'max-w-[150px] truncate text-xs text-faint')} title={trade.setup_id ?? undefined}>
                      {trade.setup_id ?? '—'}
                    </td>
                  ) : null}
                  <td className="px-2 py-1 font-sans" onClick={(e) => e.stopPropagation()}>
                    {readOnly ? (
                      <span className={cn('block max-w-[260px] truncate px-1.5 text-xs', trade.note ? 'text-text' : 'text-faint')} title={trade.note ?? undefined} data-testid="trade-note-text">
                        {trade.note ?? '—'}
                      </span>
                    ) : (
                      <NoteCell sessionId={report.session.id} trade={trade} />
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Pager page={current} pages={pages} total={rows.length} onPage={setPage} />
    </Card>
  )
}

/** A remark the user keeps with a trade. Saving it changes nothing else. */
function NoteCell({ sessionId, trade }: { sessionId: string; trade: ReportTrade }) {
  const queryClient = useQueryClient()
  const [draft, setDraft] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: (note: string) => api.setTradeNote(sessionId, trade.id, note),
    onSuccess: (saved) => {
      queryClient.setQueryData<Report>(['report', sessionId], (report) =>
        report ? { ...report, trades: report.trades.map((t) => (t.id === saved.id ? { ...t, note: saved.note } : t)) } : report,
      )
      setDraft(null)
    },
  })
  const commit = () => {
    if (draft === null) return
    if (draft.trim() === (trade.note ?? '')) setDraft(null)
    else save.mutate(draft)
  }
  if (draft === null) {
    return (
      <button
        type="button"
        onClick={() => setDraft(trade.note ?? '')}
        data-testid="trade-note"
        className="group flex h-7 w-full min-w-[160px] items-center gap-1.5 rounded-sm px-1.5 text-left text-xs hover:bg-active"
      >
        <span className={cn('max-w-[240px] truncate', trade.note ? 'text-text' : 'text-faint')}>{trade.note ?? '加上備註'}</span>
        <Pencil size={11} className="shrink-0 text-faint opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100" />
      </button>
    )
  }
  return (
    <div>
      <input
        autoFocus
        aria-label={`交易 ${trade.id} 的備註`}
        maxLength={500}
        value={draft}
        disabled={save.isPending}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === 'Enter') commit()
          if (e.key === 'Escape') setDraft(null)
        }}
        aria-invalid={save.isError}
        data-testid="trade-note-input"
        className={cn(controlClass, 'h-7 min-w-[200px] px-1.5 text-xs')}
      />
      {save.isError ? <p className="mt-0.5 text-[11px] text-loss">沒有存成功：{save.error.message}</p> : null}
    </div>
  )
}
