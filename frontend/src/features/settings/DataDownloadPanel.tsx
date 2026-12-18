import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CircleAlert, CircleCheck, Download } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api, type DataDownloadStatus } from '@/shared/api/client'
import { cn } from '@/shared/lib/cn'
import { Button } from '@/shared/ui/Button'
import { controlClass } from '@/shared/ui/controlClass'
import { addMonths, monthOf, progressOf, rangeError } from './downloadView'

const SYMBOLS = ['EURUSD', 'XAUUSD'] as const
const KEY = ['data-download'] as const

/** Download Exness tick history into this computer and watch it arrive. */
export function DataDownloadPanel() {
  const queryClient = useQueryClient()
  const [today] = useState(() => new Date())
  const lastMonth = addMonths(monthOf(today), -1)
  const [symbol, setSymbol] = useState<string>('EURUSD')
  const [first, setFirst] = useState(addMonths(lastMonth, -2))
  const [last, setLast] = useState(lastMonth)
  const status = useQuery({
    queryKey: KEY,
    queryFn: api.dataDownload,
    staleTime: 0,
    refetchInterval: (query) => (query.state.data?.download?.state === 'RUNNING' ? 800 : false),
  })
  const start = useMutation({
    mutationFn: () => api.startDataDownload(symbol, first, last),
    onSuccess: (next) => queryClient.setQueryData<DataDownloadStatus>(KEY, next),
  })
  const download = status.data?.download ?? null
  const running = download?.state === 'RUNNING'

  // When a download ends, the list of datasets has changed.
  const wasRunning = useRef(false)
  useEffect(() => {
    if (wasRunning.current && !running) void queryClient.invalidateQueries({ queryKey: ['datasets'] })
    wasRunning.current = running
  }, [running, queryClient])

  if (!status.data?.available) return null
  const error = rangeError(first, last, today, status.data.max_months)
  const progress = download && running ? progressOf(download) : null

  return (
    <div className="border-b border-border px-4 py-3" data-testid="data-download" data-state={download?.state ?? 'NONE'}>
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1 text-xs text-muted">
          商品
          <select className={cn(controlClass, 'w-[120px]')} value={symbol} disabled={running} onChange={(e) => setSymbol(e.target.value)} data-testid="download-symbol">
            {SYMBOLS.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted">
          從
          <input type="month" className={cn(controlClass, 'tabular w-[150px]')} value={first} max={lastMonth} disabled={running} onChange={(e) => setFirst(e.target.value)} data-testid="download-first" />
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted">
          到
          <input type="month" className={cn(controlClass, 'tabular w-[150px]')} value={last} max={lastMonth} disabled={running} onChange={(e) => setLast(e.target.value)} data-testid="download-last" />
        </label>
        <Button variant="primary" disabled={running || Boolean(error) || start.isPending} onClick={() => start.mutate()} data-testid="download-start">
          <Download size={15} />
          {running ? '下載中…' : '下載'}
        </Button>
        <p className="min-w-[220px] flex-1 pb-2 text-xs text-faint">
          每個月一個檔案；近期 EURUSD 每月約 5–7 MB，XAUUSD 約 55–80 MB。下載後會檢查並轉成回測用的格式。
        </p>
      </div>

      {error && !running ? (
        <p className="mt-2 text-xs text-loss" role="alert" data-testid="download-form-error">
          {error}
        </p>
      ) : null}
      {start.isError ? (
        <p className="mt-2 flex items-center gap-1.5 text-xs text-loss" role="alert" data-testid="download-start-error">
          <CircleAlert size={14} />
          {start.error.message}
        </p>
      ) : null}

      {download && progress ? (
        <div className="mt-3" role="status" data-testid="download-progress">
          <div className="flex items-baseline justify-between gap-3 text-xs">
            <span className="text-text">
              {download.symbol} {download.first_month}
              {download.first_month === download.last_month ? '' : ` 至 ${download.last_month}`}：{progress.text}
            </span>
            {progress.fraction !== null ? <span className="tabular text-muted">{Math.floor(progress.fraction * 100)}%</span> : null}
          </div>
          <div
            className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-elevated"
            role="progressbar"
            aria-label="下載進度"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={progress.fraction === null ? undefined : Math.floor(progress.fraction * 100)}
          >
            {progress.fraction === null ? (
              <div className="h-full w-1/3 animate-pulse rounded-full bg-accent motion-reduce:animate-none" />
            ) : (
              <div className="h-full rounded-full bg-accent transition-[width] duration-300" style={{ width: `${progress.fraction * 100}%` }} />
            )}
          </div>
          <p className="mt-1.5 text-[11px] text-faint">可以離開這個頁面，下載會繼續；關閉程式則會中斷，下次重新下載即可（已下載完的月份不會重抓）。</p>
        </div>
      ) : null}
      {download?.state === 'COMPLETED' && !start.isError ? (
        <p className="mt-3 flex items-center gap-1.5 text-xs text-profit" role="status" data-testid="download-done">
          <CircleCheck size={14} />
          {download.symbol} {download.first_month}
          {download.first_month === download.last_month ? '' : ` 至 ${download.last_month}`} 已下載並匯入，可以用來建立回測了。
        </p>
      ) : null}
      {download?.state === 'FAILED' && !start.isError ? (
        <p className="mt-3 flex items-center gap-1.5 text-xs text-loss" role="alert" data-testid="download-failed">
          <CircleAlert size={14} />
          下載沒有完成：{download.error}
        </p>
      ) : null}
    </div>
  )
}
