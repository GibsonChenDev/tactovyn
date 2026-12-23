import { useMemo } from 'react'
import { ORDER_STATE_LABEL, orderReason } from '@/features/trading/labels'
import type { Order, SignalIntent, StrategyState } from '@/shared/api/client'
import { isSingleTimeframe } from '@/features/sessions/labels'
import { cn } from '@/shared/lib/cn'
import { formatDateTime } from '@/shared/lib/time'
import { buildBreakRows, type BreakRow } from './breakRows'
import { buildSetupRows, type SetupRow } from './setupRows'
import { DIRECTION_LABEL } from './structureLayer'

const th = 'sticky top-0 z-[1] bg-surface px-3 py-1.5 text-left text-[11px] font-medium whitespace-nowrap text-faint'
const td = 'px-3 py-1.5 whitespace-nowrap'
const num = 'text-right'

function Outcome({ row, completed }: { row: SetupRow; completed: boolean }) {
  if (row.outcome === 'SIGNAL') return <span className="font-medium text-accent">已出訊號</span>
  if (row.outcome === 'WAITING') {
    if (completed) return <span className="text-faint">回測結束時仍在等待，未出訊號</span>
    return (
      <span className="text-text">
        等待次週期 CHoCH
        {row.anchorBarsLeft !== null ? <span className="ml-1.5 text-faint">剩 {row.anchorBarsLeft} 根主週期</span> : null}
      </span>
    )
  }
  return <span className="text-faint">{row.outcome === 'EXPIRED' ? '已到期，未出訊號' : '被新的候選取代'}</span>
}

/** What the execution policy did with a signal, in an automatic backtest. */
function AutoOrder({ intent, order }: { intent: SignalIntent | undefined; order: Order | undefined }) {
  if (!intent) return <span className="text-faint">—</span>
  if (intent.outcome === 'REJECTED') {
    return (
      <span className="text-warning" title={intent.reason_message ?? undefined}>
        未下單：{intent.reason_message ?? intent.reason_code}
      </span>
    )
  }
  return (
    <span className="text-text">
      委託 #{intent.order_id}
      {order ? (
        <span className="ml-1.5 text-faint">
          {ORDER_STATE_LABEL[order.state]}
          {order.state !== 'FILLED' && order.reason ? `（${orderReason(order)}）` : ''}
        </span>
      ) : null}
    </span>
  )
}

interface StructureBreaksProps {
  rows: BreakRow[]
  timeframe: string
  /** The timeframes this backtest worked out. */
  known: string[]
  onLocate?: (utcMs: number) => void
}

/** What a break says about the trend. */
function meaning(row: BreakRow): string {
  if (row.kind === 'CHoCH') return row.direction === 'LONG' ? '，轉強' : '，轉弱'
  return row.kind === 'Liq Sweep' ? '，流動性掃蕩，趨勢不變' : '，趨勢延續'
}

/** For a strategy that describes structure only: the levels it saw broken, newest first. */
function StructureBreaks({ rows, timeframe, known, onLocate }: StructureBreaksProps) {
  if (!known.includes(timeframe)) {
    return (
      <p className="px-3 py-6 text-center text-xs text-faint" data-testid="signals-not-worked-out">
        這個回測沒有計算 {timeframe} 的結構，有計算的時間框架是 {known.join('、')}。
      </p>
    )
  }
  if (rows.length === 0) {
    return (
      <p className="px-3 py-6 text-center text-xs text-faint" data-testid="signals-empty">
        到目前的回放位置為止，還沒有出現 CHoCH、BOS 或 Liq Sweep。這個策略版本只描述結構，不產生訊號。
      </p>
    )
  }
  return (
    <table className="w-full border-collapse" data-testid="breaks-table">
      <thead>
        <tr>
          <th className={th}>突破的時間</th>
          <th className={th}>種類</th>
          <th className={th}>方向</th>
          <th className={cn(th, num)}>被突破的價位</th>
          <th className={cn(th, num)}>那根 K 線的收盤價</th>
          <th className={th}>該點出現的時間</th>
        </tr>
      </thead>
      <tbody>
        {[...rows].reverse().map((row) => (
          <tr
            key={row.id}
            data-testid="break-row"
            data-kind={row.kind}
            data-direction={row.direction}
            onClick={onLocate ? () => onLocate(row.atUtcMs) : undefined}
            className={cn('border-t border-border', onLocate && 'cursor-pointer hover:bg-hover')}
          >
            <td className={td}>{formatDateTime(row.atUtcMs)}</td>
            <td className={cn(td, row.kind === 'CHoCH' ? 'font-medium text-text' : 'text-muted')}>{row.kind}</td>
            <td className={cn(td, row.direction === 'LONG' ? 'text-profit' : 'text-loss')}>
              {row.direction === 'LONG' ? `突破${row.levelLabel}` : `跌破${row.levelLabel}`}
              {meaning(row)}
            </td>
            <td className={cn(td, num)}>{row.level}</td>
            <td className={cn(td, num)}>{row.close}</td>
            <td className={td}>{formatDateTime(row.levelAtUtcMs)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

interface SignalsTabProps {
  state: StrategyState | undefined
  error: Error | null
  /** Automatic backtests only: one entry per signal. */
  intents?: SignalIntent[]
  orders?: Order[]
  /** The backtest has reached its end date. */
  completed: boolean
  /** The timeframe on the chart being looked at: structure is listed for it alone. The strategy's own by default. */
  viewing?: string
  /** Scroll the charts to a moment. */
  /** Absent where there is no chart to show the signal on. */
  onLocate?: (utcMs: number) => void
}

/** Every setup the strategy has started up to the replay clock, and what became of it. */
export function SignalsTab({ state, error, intents, orders, completed, viewing, onLocate }: SignalsTabProps) {
  const rows = useMemo(() => buildSetupRows(state), [state])
  const timeframe = viewing ?? state?.anchor_timeframe
  const breaks = useMemo(() => buildBreakRows(state, timeframe), [state, timeframe])
  const intentBySignal = useMemo(() => new Map((intents ?? []).map((intent) => [intent.signal_id, intent])), [intents])
  const orderById = useMemo(() => new Map((orders ?? []).map((order) => [order.id, order])), [orders])
  const automatic = intents !== undefined
  const swingCount = useMemo(
    () => (state ? state.events.filter((event) => event.type === 'SWING_CONFIRMED' && event.timeframe === timeframe).length : 0),
    [state, timeframe],
  )
  const givesSignals = state?.gives_signals ?? true
  if (!state) {
    return <p className="px-3 py-6 text-center text-xs text-faint">{error ? `無法載入策略狀態：${error.message}` : '載入策略狀態中…'}</p>
  }
  const shown = timeframe ?? state.anchor_timeframe
  const known = state.timeframes?.length ? state.timeframes : [state.anchor_timeframe]
  // Each timeframe of a one-timeframe strategy starts by itself: when its first swing is final.
  const warmingUp = isSingleTimeframe(state) ? known.includes(shown) && swingCount === 0 : state.warming_up
  return (
    <>
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-border px-3 py-1.5 text-[11px] text-muted" data-testid="strategy-status">
        {isSingleTimeframe(state) ? (
          <span data-testid="strategy-swing-count">
            時間框架 {shown} · 已定案 {swingCount} 個波段高低點 · {['CHoCH', 'BOS', 'Liq Sweep'].map((kind) => `${kind} ${breaks.filter((row) => row.kind === kind).length} 次`).join(' · ')}
          </span>
        ) : (
          <span>
            主週期 {state.anchor_timeframe} · 次週期 {state.confirm_timeframe}
          </span>
        )}
        {warmingUp ? (
          <span className="text-warning" data-testid="strategy-warming-up">
            {isSingleTimeframe(state) ? '暖機中：還沒有任何已定案的波段高低點' : '暖機中：已確認的高低點還不足兩組，暫時不會出現候選'}
          </span>
        ) : (
          <span data-testid="strategy-running">{completed ? '已跑完整段期間' : '偵測中'} · 只使用已收線的 K 線</span>
        )}
        {state.strategy_status === 'PROVISIONAL' ? <span className="text-warning">暫定規則，未校準，僅供研究</span> : null}
        {givesSignals ? (
          <span className="text-faint">{automatic ? '每個訊號依設定的規則最多下一張市價單' : '訊號是結構事實，不會自動下單'}</span>
        ) : null}
      </p>
      {!givesSignals ? (
        <StructureBreaks rows={breaks} timeframe={shown} known={known} onLocate={onLocate} />
      ) : rows.length === 0 ? (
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
              {automatic ? <th className={th}>自動委託</th> : null}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr
                key={row.setupId}
                data-testid="signal-row"
                data-outcome={row.outcome}
                onClick={onLocate ? () => onLocate(row.resolvedAtUtcMs ?? row.setupAtUtcMs) : undefined}
                className={cn('border-t border-border', onLocate && 'cursor-pointer hover:bg-hover')}
              >
                <td className={td}>{formatDateTime(row.setupAtUtcMs)}</td>
                <td className={cn(td, 'font-medium', row.direction === 'LONG' ? 'text-profit' : 'text-loss')}>{DIRECTION_LABEL[row.direction]}</td>
                <td className={cn(td, num)}>
                  {row.setupLevel}
                  {row.otherLevelBroken ? <span className="ml-1.5 text-faint">另一側也被突破</span> : null}
                </td>
                <td className={td}>
                  <Outcome row={row} completed={completed} />
                </td>
                <td className={td}>{row.resolvedAtUtcMs ? formatDateTime(row.resolvedAtUtcMs) : '—'}</td>
                <td className={cn(td, num)}>{row.chochLevel ?? '—'}</td>
                <td className={cn(td, num)}>{row.signalClose ?? '—'}</td>
                <td className={cn(td, num)}>{row.stopReference ?? '—'}</td>
                {automatic ? (
                  <td className={td} data-testid="signal-intent">
                    {row.outcome === 'SIGNAL' ? (
                      <AutoOrder
                        intent={intentBySignal.get(`${row.setupId}:SIGNAL_READY`)}
                        order={orderById.get(intentBySignal.get(`${row.setupId}:SIGNAL_READY`)?.order_id ?? -1)}
                      />
                    ) : (
                      <span className="text-faint">—</span>
                    )}
                  </td>
                ) : null}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}
