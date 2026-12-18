import { useMemo } from 'react'
import type { StrategyState } from '@/shared/api/client'
import { cn } from '@/shared/lib/cn'
import { formatDateTime } from '@/shared/lib/time'
import { buildSetupRows, type SetupRow } from './setupRows'
import { DIRECTION_LABEL } from './structureLayer'

const th = 'sticky top-0 z-[1] bg-surface px-3 py-1.5 text-left text-[11px] font-medium whitespace-nowrap text-faint'
const td = 'px-3 py-1.5 whitespace-nowrap'
const num = 'text-right'

function Outcome({ row }: { row: SetupRow }) {
  if (row.outcome === 'SIGNAL') return <span className="font-medium text-accent">已出訊號</span>
  if (row.outcome === 'WAITING') {
    return (
      <span className="text-text">
        等待次週期 CHoCH
        {row.anchorBarsLeft !== null ? <span className="ml-1.5 text-faint">剩 {row.anchorBarsLeft} 根主週期</span> : null}
      </span>
    )
  }
  return <span className="text-faint">{row.outcome === 'EXPIRED' ? '已到期，未出訊號' : '被新的候選取代'}</span>
}

interface SignalsTabProps {
  state: StrategyState | undefined
  error: Error | null
  /** Scroll the charts to a moment. */
  onLocate: (utcMs: number) => void
}

/** Every setup the strategy has started up to the replay clock, and what became of it. */
export function SignalsTab({ state, error, onLocate }: SignalsTabProps) {
  const rows = useMemo(() => buildSetupRows(state), [state])
  if (!state) {
    return <p className="px-3 py-6 text-center text-xs text-faint">{error ? `無法載入策略狀態：${error.message}` : '載入策略狀態中…'}</p>
  }
  return (
    <>
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-border px-3 py-1.5 text-[11px] text-muted" data-testid="strategy-status">
        <span>
          主週期 {state.anchor_timeframe} · 次週期 {state.confirm_timeframe}
        </span>
        {state.warming_up ? (
          <span className="text-warning" data-testid="strategy-warming-up">
            暖機中：已確認的高低點還不足兩組，暫時不會出現候選
          </span>
        ) : (
          <span data-testid="strategy-running">偵測中 · 只使用已收線的 K 線</span>
        )}
        {state.strategy_status === 'PROVISIONAL' ? <span className="text-warning">暫定規則，未校準，僅供研究</span> : null}
        <span className="text-faint">訊號是結構事實，不會自動下單</span>
      </p>
      {rows.length === 0 ? (
        <p className="px-3 py-6 text-center text-xs text-faint" data-testid="signals-empty">
          到目前的回放位置為止，策略還沒有建立任何候選。
        </p>
      ) : (
        <table className="w-full border-collapse" data-testid="signals-table">
          <thead>
            <tr>
              <th className={th}>候選建立</th>
              <th className={th}>方向</th>
              <th className={cn(th, num)}>主週期跌破／突破價</th>
              <th className={th}>狀態</th>
              <th className={th}>結果時間</th>
              <th className={cn(th, num)}>CHoCH 價位</th>
              <th className={cn(th, num)}>訊號收盤</th>
              <th className={cn(th, num)}>結構停損參考</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr
                key={row.setupId}
                data-testid="signal-row"
                data-outcome={row.outcome}
                onClick={() => onLocate(row.resolvedAtUtcMs ?? row.setupAtUtcMs)}
                className="cursor-pointer border-t border-border hover:bg-hover"
              >
                <td className={td}>{formatDateTime(row.setupAtUtcMs)}</td>
                <td className={cn(td, 'font-medium', row.direction === 'LONG' ? 'text-profit' : 'text-loss')}>{DIRECTION_LABEL[row.direction]}</td>
                <td className={cn(td, num)}>
                  {row.setupLevel}
                  {row.otherLevelBroken ? <span className="ml-1.5 text-faint">另一側也被突破</span> : null}
                </td>
                <td className={td}>
                  <Outcome row={row} />
                </td>
                <td className={td}>{row.resolvedAtUtcMs ? formatDateTime(row.resolvedAtUtcMs) : '—'}</td>
                <td className={cn(td, num)}>{row.chochLevel ?? '—'}</td>
                <td className={cn(td, num)}>{row.signalClose ?? '—'}</td>
                <td className={cn(td, num)}>{row.stopReference ?? '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}
