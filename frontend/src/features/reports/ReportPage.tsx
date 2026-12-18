import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, CandlestickChart, Download } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { policyText } from '@/features/auto/policyText'
import { MODE_LABEL, strategyLabel } from '@/features/sessions/labels'
import { SignalsTab } from '@/features/strategy/SignalsTab'
import { useStrategyState } from '@/features/strategy/useStrategyState'
import { formatSigned, formatSignedMoney, pnlClass } from '@/features/trading/format'
import { api, ApiError, type Report } from '@/shared/api/client'
import { DISPLAY_TIME_ZONE_LABEL, formatDateTime } from '@/shared/lib/time'
import { DataBadge, ProvisionalBadge } from '@/shared/ui/Badges'
import { Button } from '@/shared/ui/Button'
import { PageState } from '@/shared/ui/PageState'
import { Segmented } from '@/shared/ui/Segmented'
import { OverviewTab } from './OverviewTab'
import { Card, Kpi } from './parts'
import { orNA } from './reportView'
import { RrTab } from './RrTab'
import { TradesTab } from './TradesTab'

type Tab = 'overview' | 'rr' | 'trades' | 'signals'

const linkButton =
  'inline-flex h-9 shrink-0 items-center gap-1.5 rounded-md border border-border-strong bg-surface px-3.5 text-[13px] whitespace-nowrap text-text transition-colors duration-150 hover:bg-hover'

/** Route `/sessions/:sessionId/report`. */
export function ReportPage() {
  const { sessionId = '' } = useParams()
  const report = useQuery({
    queryKey: ['report', sessionId],
    queryFn: () => api.report(sessionId),
    staleTime: 0,
    retry: (failures, error) => !(error instanceof ApiError && [404, 409].includes(error.status)) && failures < 1,
  })
  const back = (
    <Link to={`/sessions/${sessionId}`} className="text-[13px] text-accent hover:underline">
      回到這個回測
    </Link>
  )
  if (report.error instanceof ApiError && report.error.code === 'REPORT_NOT_READY') {
    return <PageState title="自動回測完成後才有報表" body="尚未執行、執行中、已取消或失敗的自動回測沒有正式結果，所以不顯示任何績效數字。" action={back} className="h-full" />
  }
  if (report.isError) {
    return (
      <PageState
        title="無法載入報表"
        body={report.error.message}
        action={<Button onClick={() => void report.refetch()}>重試</Button>}
        className="h-full"
      />
    )
  }
  if (!report.data) return <PageState title="載入報表中…" className="h-full" />
  return <ReportView key={sessionId} report={report.data} />
}

function ReportView({ report }: { report: Report }) {
  const navigate = useNavigate()
  const [tab, setTab] = useState<Tab>('overview')
  const { session, performance: p, account } = report
  const config = session.config
  const datasets = useQuery({ queryKey: ['datasets'], queryFn: api.datasets })
  const strategies = useQuery({ queryKey: ['strategies'], queryFn: api.strategies })
  const dataset = datasets.data?.find((d) => d.id === session.dataset_id)
  const open = p.open_now + p.open_at_end
  const locate = (utcMs: number) => void navigate(`/sessions/${session.id}?at=${utcMs}`)

  return (
    <div className="mx-auto flex w-full max-w-[1360px] flex-col gap-4 px-6 py-6 lg:px-8" data-testid="report" data-session-id={session.id}>
      <header>
        <Link to="/" className="inline-flex items-center gap-1 text-xs text-muted hover:text-text">
          <ArrowLeft size={13} />
          回測列表
        </Link>
        <div className="mt-2 flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
          <div className="min-w-0">
            <h1 className="truncate text-[22px] font-semibold tracking-[-0.01em] text-text" data-testid="report-title">
              {session.name}
            </h1>
            <div className="mt-2 flex flex-wrap items-center gap-x-2.5 gap-y-1.5 text-[13px]">
              <span className="font-medium text-text">{session.symbol}</span>
              <span className="rounded-sm bg-elevated px-1.5 py-0.5 text-[11px] text-muted">{MODE_LABEL[session.mode]}</span>
              <span className="tabular text-muted">
                {config.start_date} – {config.end_date}
              </span>
              <span className="tabular text-muted">
                {strategyLabel(config, strategies.data)} · {config.anchor_timeframe}／{config.confirm_timeframe}
              </span>
              {config.strategy_status === 'PROVISIONAL' ? <ProvisionalBadge /> : null}
              {dataset ? <DataBadge dataset={dataset} /> : null}
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <Link to={`/sessions/${session.id}`} className={linkButton} data-testid="report-open-chart">
              <CandlestickChart size={15} />
              查看圖表
            </Link>
            <a href={api.tradesCsvUrl(session.id)} download className={linkButton} data-testid="report-csv">
              <Download size={15} />
              匯出交易 CSV
            </a>
          </div>
        </div>
        <p className="tabular mt-3 text-xs leading-relaxed text-faint" data-testid="report-assumptions">
          初始資金 {Number(config.account.initial_balance).toLocaleString('en-US')} {account.currency} · 每筆風險 {Number(config.account.risk_pct)}%（以當時已實現餘額計）·
          槓桿 1:{config.account.leverage} · {session.mode === 'AUTO' ? `進出場規則：${policyText(config).split(' · 每筆風險')[0]} · ` : ''}
          成本：歷史 Bid/Ask 點差，不含手續費、隔夜利息與滑價 · {DISPLAY_TIME_ZONE_LABEL}
        </p>
      </header>

      {report.provisional ? (
        <p className="rounded-md border border-warning/40 bg-warning-soft px-3 py-2 text-xs text-warning" data-testid="report-provisional">
          這個人工回測還在進行中。以下是截至回放位置 {formatDateTime(report.as_of_utc_ms)} 的暫時數字，繼續回放後會改變。
        </p>
      ) : null}
      {config.strategy_status === 'PROVISIONAL' ? (
        <p className="rounded-md border border-border px-3 py-2 text-xs text-muted">
          策略 {config.strategy_version} 是尚未校準的暫定規則。這份報表只供研究，不代表已驗證的績效或交易建議。
        </p>
      ) : null}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6" data-testid="report-kpis">
        <Kpi
          label="已實現損益"
          value={formatSignedMoney(p.net_pnl)}
          tone={pnlClass(p.net_pnl)}
          detail={open ? `另有未實現 ${formatSignedMoney(account.unrealized)}，不計入` : account.currency}
          testId="kpi-net-pnl"
        />
        <Kpi label="報酬率" value={formatSigned(p.return_pct, '%')} tone={pnlClass(p.return_pct)} detail="已實現損益 ÷ 初始資金" testId="kpi-return" />
        <Kpi label="勝率" value={orNA(p.win_rate_pct, '%')} detail={p.closed ? `${p.wins} 勝 ／ ${p.closed} 筆${p.flat ? `（持平 ${p.flat}）` : ''}` : '沒有已完成的交易'} testId="kpi-win-rate" />
        <Kpi
          label="最大回撤"
          value={`${account.max_equity_drawdown_pct.toFixed(2)}%`}
          detail={`淨值，含未實現 · ${Number(account.max_equity_drawdown).toLocaleString('en-US', { maximumFractionDigits: 2 })}`}
          testId="kpi-drawdown"
        />
        <Kpi label="最大連續停損" value={p.max_consecutive_sl} detail={`最大連續虧損 ${p.max_consecutive_losses} 筆`} testId="kpi-consecutive-sl" />
        <Kpi
          label="已完成交易"
          value={p.closed}
          detail={`多 ${p.closed_long} · 空 ${p.closed_short}${open ? ` · 未完成 ${open}` : ''}`}
          testId="kpi-trades"
        />
      </div>

      <Segmented
        label="報表內容"
        size="md"
        className="self-start"
        value={tab}
        onChange={setTab}
        options={[
          { value: 'overview', label: '總覽', testId: 'report-tab-overview' },
          { value: 'rr', label: 'RR 分析', testId: 'report-tab-rr' },
          { value: 'trades', label: `交易 ${report.trades.length}`, testId: 'report-tab-trades' },
          { value: 'signals', label: `訊號 ${report.counts.signals_total}`, testId: 'report-tab-signals' },
        ]}
      />

      {tab === 'overview' ? <OverviewTab report={report} /> : null}
      {tab === 'rr' ? <RrTab report={report} onLocate={locate} /> : null}
      {tab === 'trades' ? <TradesTab report={report} onLocate={locate} /> : null}
      {tab === 'signals' ? <SignalsPanel report={report} onLocate={locate} /> : null}
    </div>
  )
}

function SignalsPanel({ report, onLocate }: { report: Report; onLocate: (utcMs: number) => void }) {
  const { session, counts } = report
  const automatic = session.mode === 'AUTO'
  const strategy = useStrategyState(session.id)
  const intents = useQuery({ queryKey: ['intents', session.id], queryFn: () => api.intents(session.id), enabled: automatic })
  const trading = useQuery({ queryKey: ['report-orders', session.id], queryFn: () => api.trading(session.id), enabled: automatic })
  return (
    <Card
      title="策略訊號與候選"
      aside={
        <span className="tabular text-xs text-muted" data-testid="report-signal-counts">
          訊號 {counts.signals_total} 個（多 {counts.signals_long}／空 {counts.signals_short}）
          {automatic
            ? ` · 下單 ${counts.signals_ordered} · 未下單 ${counts.signals_rejected} · 成交 ${counts.signals_filled} · 未成交 ${counts.signals_unfilled}`
            : ' · 人工回測的委託由你自己決定，這一版不會把委託對應到訊號'}
        </span>
      }
    >
      <div className="tabular overflow-x-auto text-[13px]">
        <SignalsTab
          state={strategy.data}
          error={strategy.error}
          intents={automatic ? intents.data : undefined}
          orders={trading.data?.trading.orders}
          completed={session.state === 'COMPLETED'}
          onLocate={onLocate}
        />
      </div>
    </Card>
  )
}
