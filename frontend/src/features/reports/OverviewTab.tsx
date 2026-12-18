import { ChevronDown } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { MODE_LABEL } from '@/features/sessions/labels'
import { formatMoney, formatSigned, formatSignedMoney, pnlClass } from '@/features/trading/format'
import type { Report } from '@/shared/api/client'
import { cn } from '@/shared/lib/cn'
import { EquityCharts } from './EquityCharts'
import { Card, Empty, Stat, td, th } from './parts'
import { formatDuration, orNA, profitFactorText } from './reportView'

export function OverviewTab({ report, standalone = false }: { report: Report; standalone?: boolean }) {
  const { performance: p, account, counts, session } = report
  const [open, setOpen] = useState(false)
  const config = session.config
  const hasCurve = report.equity_curve.length > 1
  return (
    <div className="flex flex-col gap-4">
      <Card
        title="資金曲線"
        aside={
          <ul className="flex items-center gap-4 text-xs text-muted" aria-label="圖例">
            <li className="flex items-center gap-1.5">
              <span className="h-0.5 w-3.5 rounded-full bg-accent" />
              淨值（含未實現）
            </li>
            <li className="flex items-center gap-1.5">
              <span className="h-0.5 w-3.5 rounded-full bg-muted" />
              餘額（已實現）
            </li>
          </ul>
        }
      >
        {hasCurve ? (
          <div className="px-2 pt-3 pb-2">
            <EquityCharts
              curve={report.equity_curve}
              startMs={config.start_utc_ms}
              endMs={report.as_of_utc_ms}
              currency={account.currency}
            />
          </div>
        ) : (
          <Empty testId="curve-empty">還沒有成交，所以沒有資金曲線。</Empty>
        )}
        <p className="border-t border-border px-4 py-2 text-[11px] leading-relaxed text-faint">
          最大回撤以每一筆報價計算：淨值 {formatMoney(account.max_equity_drawdown)}（{account.max_equity_drawdown_pct.toFixed(2)}%，含未實現）、
          餘額 {formatMoney(account.max_balance_drawdown)}（{account.max_balance_drawdown_pct.toFixed(2)}%，只看已實現）。
          曲線為了繪圖做了抽樣，統計數字不受影響。
        </p>
      </Card>

      <Card>
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          data-testid="more-stats-toggle"
          className="flex h-11 w-full items-center justify-between px-4 text-[13px] font-semibold text-text hover:bg-hover"
        >
          完整統計
          <ChevronDown size={16} className={cn('text-muted transition-transform duration-150', open && 'rotate-180')} />
        </button>
        {open ? (
          <dl className="grid gap-x-10 border-t border-border px-4 pt-1 pb-3 md:grid-cols-2 xl:grid-cols-3" data-testid="more-stats">
            <Stat label="初始資金" value={formatMoney(account.initial_balance)} />
            <Stat label="期末餘額" hint="已實現" value={formatMoney(account.balance)} />
            <Stat label="期末淨值" hint="含未實現" value={formatMoney(account.equity)} />
            <Stat label="獲利總額" value={formatMoney(p.gross_profit)} />
            <Stat label="虧損總額" value={formatMoney(p.gross_loss)} />
            <Stat label="獲利因子" value={profitFactorText(p)} />
            <Stat label="平均每筆損益" hint={`${p.closed} 筆`} value={p.average_pnl === null ? 'N/A' : formatSignedMoney(p.average_pnl)} />
            <Stat label="平均獲利" hint={`${p.wins} 筆`} value={p.average_win === null ? 'N/A' : formatSignedMoney(p.average_win)} />
            <Stat label="平均虧損" hint={`${p.losses} 筆`} value={p.average_loss === null ? 'N/A' : formatSignedMoney(p.average_loss)} />
            <Stat label="最大單筆獲利" value={p.largest_win === null ? 'N/A' : formatSignedMoney(p.largest_win)} />
            <Stat label="最大單筆虧損" value={p.largest_loss === null ? 'N/A' : formatSignedMoney(p.largest_loss)} />
            <Stat label="平均 R" hint={`${p.r_count} 筆有效風險`} value={p.average_r === null ? 'N/A' : formatSigned(p.average_r, 'R')} />
            <Stat label="獲利／虧損／持平" value={`${p.wins}／${p.losses}／${p.flat}`} />
            <Stat label="多單／空單" value={`${p.closed_long}／${p.closed_short}`} />
            <Stat label="出場：停損／停利／手動" value={`${p.exits_sl}／${p.exits_tp}／${p.exits_manual}`} />
            <Stat label="最大連續停損" value={`${p.max_consecutive_sl} 筆`} />
            <Stat label="最大連續虧損" value={`${p.max_consecutive_losses} 筆`} />
            <Stat label="平均持倉時間" value={formatDuration(p.average_holding_ms)} />
            <Stat label="持倉時間中位數" value={formatDuration(p.median_holding_ms)} />
            <Stat label="平均最大有利幅度 MFE" value={orNA(p.average_mfe_r, 'R')} />
            <Stat label="平均最大不利幅度 MAE" value={orNA(p.average_mae_r, 'R')} />
            <Stat label="委託：成交／取消／到期未成交" value={`${counts.orders_filled}／${counts.orders_cancelled}／${counts.orders_expired}`} />
            <Stat label="策略訊號" hint="多／空" value={`${counts.signals_total}（${counts.signals_long}／${counts.signals_short}）`} />
            <Stat label="未完成交易" hint="不計入績效" value={`${p.open_now + p.open_at_end} 筆`} />
          </dl>
        ) : null}
      </Card>

      {standalone ? null : (
      <Card title="相同條件的其他回測" aside={<span className="text-xs text-faint">相同商品、資料、期間、策略版本與帳戶設定；各自獨立計算，不合併</span>}>
        {report.comparable.length === 0 ? (
          <Empty testId="comparable-empty">還沒有相同條件、已完成的其他回測可以對照。</Empty>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-[13px]" data-testid="comparable-table">
              <thead>
                <tr className="border-b border-border">
                  <th className={th}>回測</th>
                  <th className={th}>模式</th>
                  <th className={cn(th, 'text-right')}>已完成交易</th>
                  <th className={cn(th, 'text-right')}>已實現損益</th>
                  <th className={cn(th, 'text-right')}>報酬率</th>
                  <th className={cn(th, 'text-right')}>勝率</th>
                  <th className={cn(th, 'text-right')}>最大連續停損</th>
                  <th className={cn(th, 'text-right')}>最大淨值回撤</th>
                </tr>
              </thead>
              <tbody className="tabular">
                <ComparableRow
                  name={`${session.name}（本報表）`}
                  mode={MODE_LABEL[session.mode]}
                  closed={p.closed}
                  netPnl={p.net_pnl}
                  returnPct={p.return_pct}
                  winRate={p.win_rate_pct}
                  maxSl={p.max_consecutive_sl}
                  drawdown={account.max_equity_drawdown_pct}
                />
                {report.comparable.map((other) => (
                  <ComparableRow
                    key={other.id}
                    to={`/sessions/${other.id}/report`}
                    name={other.name}
                    mode={MODE_LABEL[other.mode]}
                    closed={other.closed}
                    netPnl={other.net_pnl}
                    returnPct={other.return_pct}
                    winRate={other.win_rate_pct}
                    maxSl={other.max_consecutive_sl}
                    drawdown={other.max_equity_drawdown_pct}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      )}
    </div>
  )
}

interface ComparableRowProps {
  to?: string
  name: string
  mode: string
  closed: number
  netPnl: string
  returnPct: string
  winRate: string | null
  maxSl: number
  drawdown: number
}

function ComparableRow({ to, name, mode, closed, netPnl, returnPct, winRate, maxSl, drawdown }: ComparableRowProps) {
  return (
    <tr className="border-b border-border/60 last:border-b-0" data-testid="comparable-row">
      <td className={cn(td, 'max-w-[320px] truncate font-sans')}>
        {to ? (
          <Link to={to} className="text-text hover:underline">
            {name}
          </Link>
        ) : (
          <span className="font-medium text-text">{name}</span>
        )}
      </td>
      <td className={cn(td, 'font-sans text-muted')}>{mode}</td>
      <td className={cn(td, 'text-right')}>{closed}</td>
      <td className={cn(td, 'text-right', pnlClass(netPnl))}>{formatSignedMoney(netPnl)}</td>
      <td className={cn(td, 'text-right', pnlClass(returnPct))}>{formatSigned(returnPct, '%')}</td>
      <td className={cn(td, 'text-right')}>{orNA(winRate, '%')}</td>
      <td className={cn(td, 'text-right')}>{maxSl}</td>
      <td className={cn(td, 'text-right')}>{drawdown.toFixed(2)}%</td>
    </tr>
  )
}
