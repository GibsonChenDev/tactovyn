import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChartNoAxesCombined, Copy, DatabaseZap, LineChart, Plus, Search, SearchX, Trash2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { formatSigned, pnlClass } from '@/features/trading/format'
import { api, type BacktestSession } from '@/shared/api/client'
import { cn } from '@/shared/lib/cn'
import { formatDateTime } from '@/shared/lib/time'
import { ProvisionalBadge } from '@/shared/ui/Badges'
import { Button } from '@/shared/ui/Button'
import { ConfirmDialog } from '@/shared/ui/ConfirmDialog'
import { controlClass } from '@/shared/ui/controlClass'
import { IconButton } from '@/shared/ui/IconButton'
import { PageState } from '@/shared/ui/PageState'
import { formFromSession, initialForm, type FormState } from './formModel'
import { MODE_LABEL, stateLabel, strategyLabel } from './labels'
import { NewBacktestDialog } from './NewBacktestDialog'
import { anyPending, dataBadge, dataProgress } from './dataView'
import { DATA_DOWNLOAD_KEY } from '@/features/settings/downloadView'

const ALL = ''

interface Filters {
  text: string
  symbol: string
  mode: string
  state: string
  strategy: string
  /** Show sessions whose period contains this local date. */
  date: string
}

const NO_FILTERS: Filters = { text: '', symbol: ALL, mode: ALL, state: ALL, strategy: ALL, date: '' }

function matches(session: BacktestSession, filters: Filters): boolean {
  const config = session.config
  const text = filters.text.trim().toLowerCase()
  return (
    (!text || session.name.toLowerCase().includes(text)) &&
    (!filters.symbol || session.symbol === filters.symbol) &&
    (!filters.mode || session.mode === filters.mode) &&
    (!filters.state || session.state === filters.state) &&
    (!filters.strategy || `${config.strategy_id}@${config.strategy_version}` === filters.strategy) &&
    (!filters.date || (config.start_date <= filters.date && filters.date <= config.end_date))
  )
}

interface DialogState {
  initial: FormState
  copiedFrom?: string
}

export function BacktestsPage() {
  const navigate = useNavigate()
  const sessions = useQuery({
    queryKey: ['sessions'],
    queryFn: api.sessions,
    staleTime: 0,
    // While months are downloading for a backtest, its row shows how far along they are.
    refetchInterval: (query) => (anyPending(query.state.data) ? 1500 : false),
  })
  const download = useQuery({ queryKey: DATA_DOWNLOAD_KEY, queryFn: api.dataDownload })
  const datasets = useQuery({ queryKey: ['datasets'], queryFn: api.datasets })
  const strategies = useQuery({ queryKey: ['strategies'], queryFn: api.strategies })
  const instruments = useQuery({ queryKey: ['instruments'], queryFn: api.instruments })
  const results = useQuery({ queryKey: ['session-results'], queryFn: api.sessionResults, staleTime: 0 })
  const resultById = useMemo(() => new Map(results.data?.map((r) => [r.session_id, r])), [results.data])
  const [filters, setFilters] = useState(NO_FILTERS)
  const [dialog, setDialog] = useState<DialogState | null>(null)
  const setFilter = (key: keyof Filters, value: string) => setFilters((f) => ({ ...f, [key]: value }))
  const queryClient = useQueryClient()
  const [deleting, setDeleting] = useState<BacktestSession | null>(null)
  const remove = useMutation({
    mutationFn: (id: string) => api.deleteSession(id),
    onSuccess: (_done, id) => {
      // Nothing of the deleted backtest may be served from memory afterwards.
      queryClient.setQueryData<BacktestSession[]>(['sessions'], (list) => list?.filter((s) => s.id !== id))
      void queryClient.invalidateQueries({ queryKey: ['sessions'] })
      void queryClient.invalidateQueries({ queryKey: ['session-results'] })
      queryClient.removeQueries({ predicate: (query) => query.queryKey.includes(id) })
    },
  })

  const all = sessions.data
  const shown = useMemo(() => all?.filter((s) => matches(s, filters)) ?? [], [all, filters])
  const filtered = JSON.stringify(filters) !== JSON.stringify(NO_FILTERS)
  const states = useMemo(() => [...new Set(all?.map((s) => s.state))], [all])
  const symbols = useMemo(() => [...new Set(all?.map((s) => s.symbol))].sort(), [all])
  const versions = useMemo(
    () => [...new Set(all?.map((s) => `${s.config.strategy_id}@${s.config.strategy_version}`))],
    [all],
  )

  const queries = [sessions, datasets, strategies, instruments]
  const failed = queries.find((q) => q.isError)
  const loading = queries.some((q) => q.isPending)
  const ready = datasets.data && strategies.data && instruments.data
  const canDownload = Boolean(download.data?.available)
  const hasData = Boolean(datasets.data?.length) || canDownload

  const openNew = () => {
    if (!ready) return
    // Start on the first symbol that can be used here: any when months can be downloaded,
    // otherwise one that has imported data.
    const usable = instruments.data.find((i) => canDownload || datasets.data.some((d) => d.symbol === i.symbol))
    const first = usable ?? instruments.data[0]
    if (first) setDialog({ initial: initialForm(datasets.data, strategies.data, first, canDownload) })
  }
  const openCopy = (session: BacktestSession) => {
    if (ready) setDialog({ initial: formFromSession(session, instruments.data), copiedFrom: session.name })
  }

  return (
    <div className="mx-auto flex w-full max-w-[1280px] flex-1 flex-col px-6 py-6 lg:px-8">
      <header className="flex items-end justify-between gap-4">
        <div>
          <h1 className="text-[22px] font-semibold tracking-[-0.01em] text-text">回測</h1>
          <p className="mt-1 text-[13px] text-muted">建立人工回放或自動回測，隨時回到先前的紀錄繼續。</p>
        </div>
        <Button variant="primary" onClick={openNew} disabled={!ready || !hasData} data-testid="new-backtest">
          <Plus size={16} />
          新增回測
        </Button>
      </header>

      {failed ? (
        <PageState
          title="無法載入回測紀錄"
          body={failed.error?.message}
          action={<Button onClick={() => queries.forEach((q) => void q.refetch())}>重試</Button>}
        />
      ) : loading ? (
        <ListSkeleton />
      ) : !hasData ? (
        <PageState
          icon={<DatabaseZap size={28} />}
          title="這台電腦還沒有行情資料"
          body="回測需要先下載 Exness 的歷史逐筆報價。到「設定」選好商品與月份就能下載，完成後不用重新啟動。"
          action={
            <Link to="/settings" className="text-[13px] text-accent hover:underline" data-testid="go-download">
              前往設定下載資料
            </Link>
          }
        />
      ) : all?.length === 0 ? (
        <PageState
          icon={<LineChart size={28} />}
          title="還沒有回測紀錄"
          body="選好商品與日期，用預設值就能開始第一個回測。"
          action={
            <Button variant="primary" onClick={openNew} data-testid="empty-new-backtest">
              <Plus size={16} />
              新增回測
            </Button>
          }
        />
      ) : (
        <>
          <div className="mt-5 flex flex-wrap items-center gap-2" role="search" aria-label="篩選回測">
            <div className="relative min-w-[180px] flex-1">
              <Search size={15} className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-faint" />
              <input
                aria-label="搜尋名稱"
                placeholder="搜尋名稱"
                className={cn(controlClass, 'pl-8')}
                value={filters.text}
                onChange={(e) => setFilter('text', e.target.value)}
                data-testid="filter-text"
              />
            </div>
            <FilterSelect label="商品" value={filters.symbol} onChange={(v) => setFilter('symbol', v)} testId="filter-symbol"
              options={[[ALL, '全部商品'], ...symbols.map((s): [string, string] => [s, s])]} />
            <FilterSelect label="模式" value={filters.mode} onChange={(v) => setFilter('mode', v)} testId="filter-mode"
              options={[[ALL, '全部模式'], ['MANUAL', MODE_LABEL.MANUAL], ['AUTO', MODE_LABEL.AUTO]]} />
            <FilterSelect label="狀態" value={filters.state} onChange={(v) => setFilter('state', v)} testId="filter-state"
              options={[[ALL, '全部狀態'], ...states.map((s): [string, string] => [s, stateLabel(s)])]} />
            <FilterSelect label="策略版本" value={filters.strategy} onChange={(v) => setFilter('strategy', v)} testId="filter-strategy"
              options={[[ALL, '全部策略版本'], ...versions.map((v): [string, string] => {
                const [id = '', version = ''] = v.split('@')
                return [v, strategyLabel({ strategy_id: id, strategy_version: version }, strategies.data)]
              })]} />
            <label className="flex shrink-0 items-center gap-2 text-xs whitespace-nowrap text-muted">
              期間包含
              <input
                type="date"
                className={cn(controlClass, 'tabular w-[150px]', !filters.date && 'text-faint')}
                value={filters.date}
                onChange={(e) => setFilter('date', e.target.value)}
                data-testid="filter-date"
              />
            </label>
          </div>

          {shown.length === 0 ? (
            <PageState
              icon={<SearchX size={28} />}
              title="沒有符合條件的回測"
              action={<Button onClick={() => setFilters(NO_FILTERS)}>清除篩選</Button>}
            />
          ) : (
            <div className="mt-3 overflow-x-auto rounded-lg border border-border bg-surface">
              <table className="w-full min-w-[720px] border-collapse text-[13px]" data-testid="sessions-table">
                <thead>
                  <tr className="border-b border-border text-left text-xs text-muted">
                    <Th>名稱</Th>
                    <Th>期間</Th>
                    <Th>商品</Th>
                    <Th>模式</Th>
                    <Th className="text-right whitespace-nowrap">已實現報酬</Th>
                    <Th>狀態</Th>
                    <Th className="w-[150px]" />
                  </tr>
                </thead>
                <tbody>
                  {shown.map((session) => (
                    <tr
                      key={session.id}
                      onClick={() => void navigate(`/sessions/${session.id}`)}
                      data-testid="session-row"
                      className="cursor-pointer border-b border-border transition-colors duration-150 last:border-b-0 hover:bg-hover"
                    >
                      <td className="w-full max-w-0 py-2.5 pr-3 pl-4">
                        <Link
                          to={`/sessions/${session.id}`}
                          onClick={(e) => e.stopPropagation()}
                          className="block truncate font-medium text-text hover:underline"
                        >
                          {session.name}
                        </Link>
                        <div className="mt-0.5 flex items-center gap-1.5 text-xs text-faint">
                          <span className="truncate">
                            {strategyLabel(session.config, strategies.data)} · {session.config.anchor_timeframe}／
                            {session.config.confirm_timeframe} · 建立於 {formatDateTime(session.created_at)}
                          </span>
                          {session.config.strategy_status === 'PROVISIONAL' ? (
                            <ProvisionalBadge className="h-[18px] border-0 bg-transparent px-0" />
                          ) : null}
                        </div>
                      </td>
                      <Td className="tabular whitespace-nowrap text-muted">
                        {session.config.start_date} – {session.config.end_date}
                      </Td>
                      <Td className="font-medium whitespace-nowrap">{session.symbol}</Td>
                      <Td className="whitespace-nowrap text-muted">{MODE_LABEL[session.mode]}</Td>
                      <Td className="tabular text-right whitespace-nowrap" data-testid="session-return">
                        <RealisedReturn result={resultById.get(session.id)} />
                      </Td>
                      <Td>
                        {dataBadge(session.data) ? (
                          // Until its months have arrived, where the data stands is the state that matters.
                          <span
                            className={cn(
                              'tabular inline-flex h-6 items-center rounded-sm px-2 text-xs whitespace-nowrap',
                              session.data.state === 'FAILED' ? 'bg-loss/10 text-loss' : 'bg-accent-soft text-accent',
                            )}
                            title={dataProgress(session.data).text}
                            data-testid="session-data"
                          >
                            {dataBadge(session.data)}
                          </span>
                        ) : (
                          <span className="inline-flex h-6 items-center rounded-sm bg-elevated px-2 text-xs whitespace-nowrap text-muted">
                            {stateLabel(session.state)}
                          </span>
                        )}
                      </Td>
                      <td className="py-1.5 pr-3 pl-2">
                        <div className="flex items-center justify-end gap-1" onClick={(e) => e.stopPropagation()}>
                          <Button size="sm" onClick={() => void navigate(`/sessions/${session.id}`)}>
                            {session.state === 'CREATED' || session.state === 'DRAFT' ? '開啟' : '繼續'}
                          </Button>
                          {resultById.has(session.id) ? (
                            <IconButton label="報表" className="size-7" onClick={() => void navigate(`/sessions/${session.id}/report`)} data-testid="session-report">
                              <ChartNoAxesCombined size={14} />
                            </IconButton>
                          ) : (
                            <span className="size-7" />
                          )}
                          <IconButton label="複製設定，建立新的回測" className="size-7" onClick={() => openCopy(session)} data-testid="copy-session">
                            <Copy size={14} />
                          </IconButton>
                          <IconButton
                            label="刪除這筆回測"
                            className="size-7 hover:text-loss"
                            onClick={() => {
                              remove.reset()
                              setDeleting(session)
                            }}
                            data-testid="delete-session"
                          >
                            <Trash2 size={14} />
                          </IconButton>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {remove.isError ? (
            <p role="alert" className="mt-2 text-xs text-loss" data-testid="delete-error">
              無法刪除：{remove.error.message}
            </p>
          ) : null}
          <p className="tabular mt-2 text-xs text-faint" data-testid="sessions-count">
            {filtered ? `顯示 ${shown.length}／${all?.length ?? 0} 筆` : `共 ${all?.length ?? 0} 筆`}
          </p>
        </>
      )}

      <ConfirmDialog
        open={deleting !== null}
        title="刪除這筆回測？"
        description={`「${deleting?.name ?? ''}」的設定、交易紀錄、報表與畫線都會從這台電腦刪除，無法復原。下載的行情資料會保留。如果已經上傳到雲端後台，後台的那一份不會被刪除，需要到後台另外刪除。`}
        confirmLabel="刪除"
        onConfirm={() => deleting && remove.mutate(deleting.id)}
        onOpenChange={(open) => !open && setDeleting(null)}
      />

      {dialog && ready ? (
        <NewBacktestDialog
          datasets={datasets.data}
          strategies={strategies.data}
          instruments={instruments.data}
          canDownload={canDownload}
          initial={dialog.initial}
          copiedFrom={dialog.copiedFrom}
          onClose={() => setDialog(null)}
        />
      ) : null}
    </div>
  )
}

function Th({ children, className }: { children?: React.ReactNode; className?: string }) {
  return <th className={cn('px-3 py-2.5 font-medium first:pl-4', className)}>{children}</th>
}

function Td({ children, className, ...props }: React.TdHTMLAttributes<HTMLTableCellElement>) {
  return (
    <td className={cn('px-3 py-2.5', className)} {...props}>
      {children}
    </td>
  )
}

/** Realised return of a backtest with completed trades; a dash until there is one. */
function RealisedReturn({ result }: { result: { closed: number; return_pct: string } | undefined }) {
  if (!result || result.closed === 0) {
    return (
      <span className="text-faint" title={result ? '尚無已完成的交易' : '自動回測完成後才有結果'}>
        —
      </span>
    )
  }
  return (
    <span className={pnlClass(result.return_pct)} title={`${result.closed} 筆已完成交易`}>
      {formatSigned(result.return_pct, '%')}
    </span>
  )
}

interface FilterSelectProps {
  label: string
  value: string
  onChange: (value: string) => void
  options: [string, string][]
  testId: string
}

function FilterSelect({ label, value, onChange, options, testId }: FilterSelectProps) {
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

function ListSkeleton() {
  return (
    <div className="mt-5 flex flex-col gap-2" aria-busy="true" aria-label="載入中">
      <div className="h-9 rounded-md bg-elevated/60" />
      {[0, 1, 2, 3].map((row) => (
        <div key={row} className="h-[52px] animate-pulse rounded-md bg-elevated/40 motion-reduce:animate-none" />
      ))}
    </div>
  )
}
