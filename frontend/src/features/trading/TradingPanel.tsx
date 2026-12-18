import { ChevronDown, ChevronUp } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { SignalsTab } from '@/features/strategy/SignalsTab'
import { countSignals } from '@/features/strategy/setupRows'
import type { Order, SignalIntent, StrategyState, Trade, Trading } from '@/shared/api/client'
import { cn } from '@/shared/lib/cn'
import { formatDateTime } from '@/shared/lib/time'
import { Button } from '@/shared/ui/Button'
import { ConfirmDialog } from '@/shared/ui/ConfirmDialog'
import { IconButton } from '@/shared/ui/IconButton'
import { formatSigned, formatSignedMoney, pnlClass } from './format'
import { EXIT_LABEL, ORDER_STATE_LABEL, orderReason, SIDE_LABEL, TYPE_LABEL } from './labels'
import { useTradingUi } from './tradingStore'
import type { TradingApi } from './useTrading'

type Tab = 'positions' | 'orders' | 'trades' | 'signals'

interface TradingPanelProps {
  trading: TradingApi
  /** What the strategy has reported up to the replay clock. */
  strategy: StrategyState | undefined
  strategyError: Error | null
  /** Automatic backtests: what the execution policy did with each signal. */
  intents?: SignalIntent[]
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Scroll the charts to a moment. */
  onLocate: (utcMs: number) => void
  completed: boolean
}

const th = 'sticky top-0 z-[1] bg-surface px-3 py-1.5 text-left text-[11px] font-medium whitespace-nowrap text-faint'
const td = 'px-3 py-1.5 whitespace-nowrap'
const num = 'text-right'

function SideTag({ side }: { side: Order['side'] }) {
  return <span className={cn('font-medium', side === 'BUY' ? 'text-profit' : 'text-loss')}>{SIDE_LABEL[side]}</span>
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="px-3 py-6 text-center text-xs text-faint">{children}</p>
}

type Confirm = { kind: 'close'; trade: Trade } | { kind: 'cancel'; order: Order }

/** Positions, orders, finished trades and strategy signals of the session, under the charts. */
export function TradingPanel({ trading, strategy, strategyError, intents, open, onOpenChange, onLocate, completed }: TradingPanelProps) {
  const [tab, setTab] = useState<Tab>('positions')
  const [confirm, setConfirm] = useState<Confirm | null>(null)
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null)
  const selectedTradeId = useTradingUi((s) => s.selectedTradeId)
  const selectTrade = useTradingUi((s) => s.selectTrade)

  const data: Trading | undefined = trading.data
  const positions = data?.trades.filter((t) => t.state === 'OPEN') ?? []
  const finished = data?.trades.filter((t) => t.state !== 'OPEN') ?? []
  // Filled orders live on as positions and trades; the rest stay here with their outcome.
  const orders = data?.orders.filter((o) => o.state !== 'FILLED') ?? []
  const pending = orders.filter((o) => o.state === 'PENDING')

  const tabs: { id: Tab; label: string; count: number }[] = [
    { id: 'positions', label: '持倉', count: positions.length },
    { id: 'orders', label: '掛單', count: pending.length },
    { id: 'trades', label: '交易紀錄', count: finished.length },
    { id: 'signals', label: '策略訊號', count: countSignals(strategy) },
  ]

  const pick = (trade: Trade) => {
    selectTrade(selectedTradeId === trade.id ? null : trade.id)
    onLocate(trade.entry_ts_ms)
  }

  const runConfirmed = async () => {
    if (!confirm) return
    if (confirm.kind === 'close') {
      const outcome = await trading.closeTrade(confirm.trade.id)
      setNotice(outcome.ok ? { ok: true, text: `交易 #${confirm.trade.id} 會在下一筆報價平倉。` } : { ok: false, text: outcome.message })
    } else {
      const outcome = await trading.cancelOrder(confirm.order.id)
      setNotice(outcome.ok ? { ok: true, text: `委託 #${confirm.order.id} 已撤單。` } : { ok: false, text: outcome.message })
    }
  }

  return (
    <section aria-label="持倉與交易" data-testid="trading-panel" data-open={open} className="flex shrink-0 flex-col border-t border-border bg-surface">
      <div className="flex h-9 shrink-0 items-center gap-1 px-2">
        <div role="tablist" aria-label="持倉與交易" className="flex items-center gap-0.5">
          {tabs.map((item) => (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={open && tab === item.id}
              data-testid={`tab-${item.id}`}
              onClick={() => {
                setTab(item.id)
                onOpenChange(true)
              }}
              className={cn(
                'inline-flex h-7 items-center gap-1.5 rounded-md px-2.5 text-xs text-muted transition-colors duration-150 hover:bg-hover hover:text-text',
                open && tab === item.id && 'bg-elevated font-medium text-text',
              )}
            >
              {item.label}
              <span className={cn('tabular rounded-sm px-1 text-[11px]', item.count ? 'bg-accent-soft text-accent' : 'text-faint')} data-testid={`count-${item.id}`}>
                {item.count}
              </span>
            </button>
          ))}
        </div>
        {notice ? (
          <span role={notice.ok ? 'status' : 'alert'} className={cn('ml-3 min-w-0 truncate text-xs', notice.ok ? 'text-muted' : 'text-loss')} data-testid="panel-notice">
            {notice.text}
          </span>
        ) : null}
        <IconButton label={open ? '收合' : '展開'} className="ml-auto size-7" onClick={() => onOpenChange(!open)} data-testid="panel-toggle">
          {open ? <ChevronDown size={15} /> : <ChevronUp size={15} />}
        </IconButton>
      </div>

      {open ? (
        <div className="tabular h-[168px] overflow-auto border-t border-border text-xs text-text" role="tabpanel">
          {tab === 'signals' ? (
            <SignalsTab state={strategy} error={strategyError} intents={intents} orders={data?.orders} completed={completed} onLocate={onLocate} />
          ) : trading.error && !data ? (
            <Empty>無法載入帳戶：{trading.error.message}</Empty>
          ) : tab === 'positions' ? (
            positions.length === 0 ? (
              <Empty>目前沒有持倉。</Empty>
            ) : (
              <table className="w-full border-collapse" data-testid="positions-table">
                <thead>
                  <tr>
                    <th className={th}>編號</th>
                    <th className={th}>進場時間</th>
                    <th className={th}>方向</th>
                    <th className={cn(th, num)}>手數</th>
                    <th className={cn(th, num)}>進場價</th>
                    <th className={cn(th, num)}>停損</th>
                    <th className={cn(th, num)}>停利</th>
                    <th className={cn(th, num)}>初始風險</th>
                    <th className={cn(th, num)}>未實現損益</th>
                    <th className={cn(th, num)}>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {positions.map((trade) => (
                    <tr
                      key={trade.id}
                      data-testid={`position-${trade.id}`}
                      aria-selected={selectedTradeId === trade.id}
                      onClick={() => pick(trade)}
                      className={cn('cursor-pointer border-t border-border hover:bg-hover', selectedTradeId === trade.id && 'bg-accent-soft')}
                    >
                      <td className={td}>#{trade.id}</td>
                      <td className={td}>{formatDateTime(trade.entry_ts_ms)}</td>
                      <td className={td}>
                        <SideTag side={trade.side} />
                      </td>
                      <td className={cn(td, num)}>{trade.lots}</td>
                      <td className={cn(td, num)}>{trade.entry_price}</td>
                      <td className={cn(td, num)}>{trade.sl_price}</td>
                      <td className={cn(td, num)}>{trade.tp_price}</td>
                      <td className={cn(td, num)}>{trade.initial_risk ?? '無效'}</td>
                      <td className={cn(td, num, 'font-medium', pnlClass(trade.unrealized_pnl))} data-testid={`position-pnl-${trade.id}`}>
                        {formatSignedMoney(trade.unrealized_pnl)}
                      </td>
                      <td className={cn(td, num)}>
                        {trade.close_requested ? (
                          <span className="text-muted" data-testid={`closing-${trade.id}`}>
                            下一筆報價平倉
                          </span>
                        ) : (
                          <Button
                            size="sm"
                            className="h-6"
                            disabled={trading.busy || completed}
                            data-testid={`close-${trade.id}`}
                            onClick={(event) => {
                              event.stopPropagation()
                              setConfirm({ kind: 'close', trade })
                            }}
                          >
                            平倉
                          </Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )
          ) : tab === 'orders' ? (
            orders.length === 0 ? (
              <Empty>沒有掛單，也沒有未成交的委託紀錄。</Empty>
            ) : (
              <table className="w-full border-collapse" data-testid="orders-table">
                <thead>
                  <tr>
                    <th className={th}>編號</th>
                    <th className={th}>送出時間</th>
                    <th className={th}>方向</th>
                    <th className={th}>類型</th>
                    <th className={cn(th, num)}>手數</th>
                    <th className={cn(th, num)}>價格</th>
                    <th className={cn(th, num)}>停損</th>
                    <th className={cn(th, num)}>停利</th>
                    <th className={th}>狀態</th>
                    <th className={cn(th, num)}>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {orders.map((order) => (
                    <tr key={order.id} data-testid={`order-${order.id}`} data-state={order.state} className={cn('border-t border-border', order.state !== 'PENDING' && 'text-muted')}>
                      <td className={td}>#{order.id}</td>
                      <td className={td}>{formatDateTime(order.submitted_at_ms)}</td>
                      <td className={td}>
                        <SideTag side={order.side} />
                      </td>
                      <td className={td}>{TYPE_LABEL[order.type]}</td>
                      <td className={cn(td, num)}>{order.lots}</td>
                      <td className={cn(td, num)}>{order.limit_price ?? '下一筆報價'}</td>
                      <td className={cn(td, num)}>{order.sl_price}</td>
                      <td className={cn(td, num)}>{order.tp_price}</td>
                      <td className={td}>
                        <span className={cn(order.state === 'PENDING' && 'text-accent', order.state === 'REJECTED' && 'text-loss')}>
                          {ORDER_STATE_LABEL[order.state]}
                        </span>
                        {order.state !== 'PENDING' && orderReason(order) ? <span className="ml-1.5 text-faint">{orderReason(order)}</span> : null}
                      </td>
                      <td className={cn(td, num)}>
                        {order.state === 'PENDING' ? (
                          <Button size="sm" className="h-6" disabled={trading.busy || completed} data-testid={`cancel-${order.id}`} onClick={() => setConfirm({ kind: 'cancel', order })}>
                            撤單
                          </Button>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )
          ) : finished.length === 0 ? (
            <Empty>還沒有已平倉的交易。</Empty>
          ) : (
            <table className="w-full border-collapse" data-testid="trades-table">
              <thead>
                <tr>
                  <th className={th}>編號</th>
                  <th className={th}>進場時間</th>
                  <th className={th}>出場時間</th>
                  <th className={th}>方向</th>
                  <th className={cn(th, num)}>手數</th>
                  <th className={cn(th, num)}>進場價</th>
                  <th className={cn(th, num)}>出場價</th>
                  <th className={th}>出場原因</th>
                  <th className={cn(th, num)}>Pips</th>
                  <th className={cn(th, num)}>R</th>
                  <th className={cn(th, num)}>損益</th>
                </tr>
              </thead>
              <tbody>
                {finished.map((trade) => {
                  const leftOpen = trade.state === 'OPEN_AT_BACKTEST_END'
                  return (
                    <tr
                      key={trade.id}
                      data-testid={`trade-${trade.id}`}
                      data-state={trade.state}
                      aria-selected={selectedTradeId === trade.id}
                      onClick={() => pick(trade)}
                      className={cn('cursor-pointer border-t border-border hover:bg-hover', selectedTradeId === trade.id && 'bg-accent-soft')}
                    >
                      <td className={td}>#{trade.id}</td>
                      <td className={td}>{formatDateTime(trade.entry_ts_ms)}</td>
                      <td className={td}>{trade.exit_ts_ms ? formatDateTime(trade.exit_ts_ms) : '—'}</td>
                      <td className={td}>
                        <SideTag side={trade.side} />
                      </td>
                      <td className={cn(td, num)}>{trade.lots}</td>
                      <td className={cn(td, num)}>{trade.entry_price}</td>
                      <td className={cn(td, num)}>{trade.exit_price ?? '—'}</td>
                      <td className={td}>
                        {leftOpen ? (
                          <span className="text-warning">
                            期末未平倉
                            <span className="ml-1.5 text-faint">不計入績效 · 期末報價 {trade.end_price}，未實現 {formatSignedMoney(trade.end_unrealized_pnl)}</span>
                          </span>
                        ) : trade.exit_reason ? (
                          EXIT_LABEL[trade.exit_reason]
                        ) : (
                          '—'
                        )}
                      </td>
                      <td className={cn(td, num)}>{formatSigned(trade.pips)}</td>
                      <td className={cn(td, num)}>{trade.r_multiple ? formatSigned(trade.r_multiple, 'R') : leftOpen ? '—' : '無效'}</td>
                      <td className={cn(td, num, 'font-medium', pnlClass(trade.pnl))} data-testid={`trade-pnl-${trade.id}`}>
                        {formatSignedMoney(trade.pnl)}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </div>
      ) : null}

      <ConfirmDialog
        open={confirm !== null}
        onOpenChange={(next) => !next && setConfirm(null)}
        title={confirm?.kind === 'close' ? `平倉交易 #${confirm.trade.id}？` : `撤銷委託 #${confirm?.kind === 'cancel' ? confirm.order.id : ''}？`}
        description={
          confirm?.kind === 'close'
            ? `${SIDE_LABEL[confirm.trade.side]} ${confirm.trade.lots} 手，進場價 ${confirm.trade.entry_price}。會在下一筆歷史報價平倉，成交價以該報價為準；平倉後無法復原。`
            : '撤單後這張委託不會成交，紀錄會保留。'
        }
        confirmLabel={confirm?.kind === 'close' ? '確認平倉' : '確認撤單'}
        onConfirm={() => void runConfirmed()}
      />
    </section>
  )
}
