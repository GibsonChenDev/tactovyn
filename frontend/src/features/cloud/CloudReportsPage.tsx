import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChartNoAxesCombined, Search, SearchX, Trash2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAppInfo } from '@/app/appInfo'
import { MODE_LABEL } from '@/features/sessions/labels'
import { formatSigned, pnlClass } from '@/features/trading/format'
import { api, type CloudReport } from '@/shared/api/client'
import { cn } from '@/shared/lib/cn'
import { formatDateTime } from '@/shared/lib/time'
import { ProvisionalBadge } from '@/shared/ui/Badges'
import { Button } from '@/shared/ui/Button'
import { ConfirmDialog } from '@/shared/ui/ConfirmDialog'
import { controlClass } from '@/shared/ui/controlClass'
import { IconButton } from '@/shared/ui/IconButton'
import { PageState } from '@/shared/ui/PageState'
import { matchesReport, NO_REPORT_FILTERS, type ReportFilters } from './cloudView'

const ALL = ''

/** Cloud: the backtests uploaded from desktop programs. Read only. */
export function CloudReportsPage() {
  const navigate = useNavigate()
  const client = useQueryClient()
  const admin = useAppInfo().data?.user?.role === 'ADMIN'
  const reports = useQuery({ queryKey: ['cloud-reports'], queryFn: api.cloudReports, staleTime: 0 })
  const [filters, setFilters] = useState(NO_REPORT_FILTERS)
  const [removing, setRemoving] = useState<CloudReport | null>(null)
  const setFilter = (key: keyof ReportFilters, value: string) => setFilters((f) => ({ ...f, [key]: value }))
  const remove = useMutation({
    mutationFn: (id: string) => api.deleteCloudReport(id),
    onSuccess: () => client.invalidateQueries({ queryKey: ['cloud-reports'] }),
  })

  const all = reports.data
  const shown = useMemo(() => all?.filter((r) => matchesReport(r, filters)) ?? [], [all, filters])
  const owners = useMemo(() => [...new Set(all?.map((r) => r.owner))].sort(), [all])
  const symbols = useMemo(() => [...new Set(all?.map((r) => r.summary.symbol))].sort(), [all])
  const filtered = JSON.stringify(filters) !== JSON.stringify(NO_REPORT_FILTERS)

  return (
    <div className="mx-auto flex w-full max-w-[1280px] flex-1 flex-col px-6 py-6 lg:px-8">
      <header>
        <h1 className="text-[22px] font-semibold tracking-[-0.01em] text-text">報表</h1>
        <p className="mt-1 text-[13px] text-muted">
          {admin ? '所有帳號' : '你'}從桌面版上傳的回測與交易報表。數字由上傳的電腦計算，這裡只保存與顯示。
        </p>
      </header>

      {reports.isError ? (
        <PageState title="無法載入報表" body={reports.error.message} action={<Button onClick={() => void reports.refetch()}>重試</Button>} />
      ) : reports.isPending ? (
        <div className="mt-5 flex flex-col gap-2" aria-busy="true" aria-label="載入中">
          {[0, 1, 2].map((row) => (
            <div key={row} className="h-[52px] animate-pulse rounded-md bg-elevated/40 motion-reduce:animate-none" />
          ))}
        </div>
      ) : all?.length === 0 ? (
        <PageState
          icon={<ChartNoAxesCombined size={28} />}
          title="還沒有上傳的報表"
          body="在桌面版的「設定」連結這個後台，再到任一回測的報表頁按「上傳到後台」，報表就會出現在這裡。"
        />
      ) : (
        <>
          <div className="mt-5 flex flex-wrap items-center gap-2" role="search" aria-label="篩選報表">
            <div className="relative min-w-[180px] flex-1">
              <Search size={15} className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-faint" />
              <input
                aria-label="搜尋名稱"
                placeholder="搜尋名稱"
                className={cn(controlClass, 'pl-8')}
                value={filters.text}
                onChange={(e) => setFilter('text', e.target.value)}
                data-testid="cloud-filter-text"
              />
            </div>
            <Select label="商品" value={filters.symbol} onChange={(v) => setFilter('symbol', v)} testId="cloud-filter-symbol"
              options={[[ALL, '全部商品'], ...symbols.map((s): [string, string] => [s, s])]} />
            <Select label="類型" value={filters.mode} onChange={(v) => setFilter('mode', v)} testId="cloud-filter-mode"
              options={[[ALL, '全部類型'], ['MANUAL', MODE_LABEL.MANUAL], ['AUTO', MODE_LABEL.AUTO]]} />
            {admin ? (
              <Select label="上傳者" value={filters.owner} onChange={(v) => setFilter('owner', v)} testId="cloud-filter-owner"
                options={[[ALL, '全部上傳者'], ...owners.map((o): [string, string] => [o, o])]} />
            ) : null}
          </div>

          {shown.length === 0 ? (
            <PageState icon={<SearchX size={28} />} title="沒有符合條件的報表" action={<Button onClick={() => setFilters(NO_REPORT_FILTERS)}>清除篩選</Button>} />
          ) : (
            <div className="mt-3 overflow-x-auto rounded-lg border border-border bg-surface">
              <table className="w-full min-w-[760px] border-collapse text-[13px]" data-testid="cloud-reports-table">
                <thead>
                  <tr className="border-b border-border text-left text-xs text-muted">
                    <Th className="min-w-[220px]">名稱</Th>
                    {admin ? <Th>上傳者</Th> : null}
                    <Th>期間</Th>
                    <Th>商品</Th>
                    <Th>類型</Th>
                    <Th className="text-right whitespace-nowrap">已實現報酬</Th>
                    <Th className="hidden text-right xl:table-cell">勝率</Th>
                    <Th className="hidden text-right xl:table-cell">最大回撤</Th>
                    <Th className="text-right">交易</Th>
                    <Th className="w-[44px]" />
                  </tr>
                </thead>
                <tbody>
                  {shown.map((report) => {
                    const s = report.summary
                    const to = `/sessions/${report.id}/report`
                    return (
                      <tr
                        key={report.id}
                        onClick={() => void navigate(to)}
                        data-testid="cloud-report-row"
                        className="cursor-pointer border-b border-border transition-colors duration-150 last:border-b-0 hover:bg-hover"
                      >
                        <td className="w-full max-w-0 py-2.5 pr-3 pl-4">
                          <Link to={to} onClick={(e) => e.stopPropagation()} className="block truncate font-medium text-text hover:underline">
                            {s.name}
                          </Link>
                          <div className="mt-0.5 flex items-center gap-1.5 text-xs text-faint">
                            <span className="truncate">
                              v{s.strategy_version} · {s.anchor_timeframe}／{s.confirm_timeframe} · 上傳於 {formatDateTime(report.uploaded_at_utc_ms)}
                              {s.synthetic ? ' · 合成資料' : ''}
                            </span>
                            {s.strategy_status === 'PROVISIONAL' ? <ProvisionalBadge className="h-[18px] border-0 bg-transparent px-0" /> : null}
                          </div>
                        </td>
                        {admin ? <Td className="whitespace-nowrap text-muted" data-testid="cloud-report-owner">{report.owner}</Td> : null}
                        <Td className="tabular whitespace-nowrap text-muted">
                          {s.start_date} – {s.end_date}
                        </Td>
                        <Td className="font-medium whitespace-nowrap">{s.symbol}</Td>
                        <Td className="whitespace-nowrap text-muted">
                          {MODE_LABEL[s.mode]}
                          {s.provisional ? <span className="ml-1 text-xs text-warning">進行中</span> : null}
                        </Td>
                        <Td className={cn('tabular text-right whitespace-nowrap', s.closed ? pnlClass(s.return_pct) : 'text-faint')} data-testid="cloud-report-return">
                          {s.closed ? formatSigned(s.return_pct, '%') : '—'}
                        </Td>
                        <Td className="tabular hidden text-right whitespace-nowrap text-muted xl:table-cell">{s.win_rate_pct === null ? '—' : `${s.win_rate_pct}%`}</Td>
                        <Td className="tabular hidden text-right whitespace-nowrap text-muted xl:table-cell">{s.max_equity_drawdown_pct.toFixed(2)}%</Td>
                        <Td className="tabular text-right text-muted">{s.closed}</Td>
                        <td className="py-1.5 pr-3 pl-1" onClick={(e) => e.stopPropagation()}>
                          <IconButton label="從後台刪除這份報表" className="size-7" onClick={() => setRemoving(report)} data-testid="cloud-report-delete">
                            <Trash2 size={14} />
                          </IconButton>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
          {remove.isError ? (
            <p role="alert" className="mt-2 text-xs text-loss">
              刪除失敗：{remove.error.message}
            </p>
          ) : null}
          <p className="tabular mt-2 text-xs text-faint" data-testid="cloud-reports-count">
            {filtered ? `顯示 ${shown.length}／${all?.length ?? 0} 份` : `共 ${all?.length ?? 0} 份`}
          </p>
        </>
      )}

      <ConfirmDialog
        open={removing !== null}
        title="從後台刪除這份報表？"
        description={`「${removing?.summary.name ?? ''}」會從雲端後台移除。上傳者電腦上的回測不受影響，之後可以再上傳。`}
        confirmLabel="刪除"
        onConfirm={() => removing && remove.mutate(removing.id)}
        onOpenChange={(open) => !open && setRemoving(null)}
      />
    </div>
  )
}

function Th({ children, className }: { children?: React.ReactNode; className?: string }) {
  return <th className={cn('px-3 py-2.5 font-medium whitespace-nowrap first:pl-4', className)}>{children}</th>
}

function Td({ children, className, ...props }: React.TdHTMLAttributes<HTMLTableCellElement>) {
  return (
    <td className={cn('px-3 py-2.5', className)} {...props}>
      {children}
    </td>
  )
}

interface SelectProps {
  label: string
  value: string
  onChange: (value: string) => void
  options: [string, string][]
  testId: string
}

function Select({ label, value, onChange, options, testId }: SelectProps) {
  return (
    <select aria-label={label} className={cn(controlClass, 'w-auto min-w-[112px]')} value={value} onChange={(e) => onChange(e.target.value)} data-testid={testId}>
      {options.map(([optionValue, text]) => (
        <option key={optionValue} value={optionValue}>
          {text}
        </option>
      ))}
    </select>
  )
}
