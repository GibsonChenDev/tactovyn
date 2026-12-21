import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CircleAlert, CircleCheck, Download } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api, type DataDownloadStatus, type Instrument } from '@/shared/api/client'
import { cn } from '@/shared/lib/cn'
import { Button } from '@/shared/ui/Button'
import { controlClass } from '@/shared/ui/controlClass'
import { availabilityText, groupInstruments, holesOf } from '@/shared/lib/instruments'
import { DATA_DOWNLOAD_KEY, activityOf, addMonths, availableMonths, isBusy, monthCount, monthOf, rangeError } from './downloadView'

/** Download Exness months into this computer ahead of time, and watch the queue. Creating a
 * backtest fetches its own months too, so this is only needed to prepare in advance. */
export function DataDownloadPanel({ instruments }: { instruments: Instrument[] }) {
  const queryClient = useQueryClient()
  const [today] = useState(() => new Date())
  const lastMonth = addMonths(monthOf(today), -1)
  const [symbol, setSymbol] = useState<string>('EURUSD')
  const [first, setFirst] = useState(addMonths(lastMonth, -2))
  const [last, setLast] = useState(lastMonth)
  const status = useQuery({
    queryKey: DATA_DOWNLOAD_KEY,
    queryFn: api.dataDownload,
    staleTime: 0,
    refetchInterval: (query) => (isBusy(query.state.data) ? 800 : false),
  })
  const start = useMutation({
    mutationFn: () => api.startDataDownload(symbol, first, last),
    onSuccess: (next) => queryClient.setQueryData<DataDownloadStatus>(DATA_DOWNLOAD_KEY, next),
  })
  const data = status.data
  const busy = isBusy(data)

  // Each month that arrives is a new dataset.
  const finished = data?.finished.length ?? 0
  const seen = useRef(finished)
  useEffect(() => {
    if (finished !== seen.current) void queryClient.invalidateQueries({ queryKey: ['datasets'] })
    seen.current = finished
  }, [finished, queryClient])

  if (!data?.available) return null
  const spans = instruments.find((i) => i.symbol === symbol)?.data_spans ?? []
  const error = rangeError(first, last, today, symbol, spans)
  const months = error ? 0 : availableMonths(first, last, spans)
  const skipped = error ? 0 : monthCount(first, last) - months
  const firstMonth = spans[0]?.first
  const activities = [data.importing, data.downloading].filter((a) => a !== null)
  const waiting = data.queued.length - activities.length
  const lastDone = data.finished.at(-1)

  return (
    <div className="border-b border-border px-4 py-3" data-testid="data-download" data-state={busy ? 'RUNNING' : data.failed.length ? 'FAILED' : 'IDLE'}>
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1 text-xs text-muted">
          商品
          <select className={cn(controlClass, 'w-[190px]')} value={symbol} onChange={(e) => setSymbol(e.target.value)} data-testid="download-symbol">
            {groupInstruments(instruments).map((group) => (
              <optgroup key={group.category} label={group.label}>
                {group.instruments.map((i) => (
                  <option key={i.symbol} value={i.symbol}>
                    {i.symbol}　{i.name}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted">
          從
          <input type="month" className={cn(controlClass, 'tabular w-[150px]')} value={first} min={firstMonth} max={lastMonth} onChange={(e) => setFirst(e.target.value)} data-testid="download-first" />
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted">
          到
          <input type="month" className={cn(controlClass, 'tabular w-[150px]')} value={last} min={firstMonth} max={lastMonth} onChange={(e) => setLast(e.target.value)} data-testid="download-last" />
        </label>
        <Button variant="primary" disabled={Boolean(error) || start.isPending} onClick={() => start.mutate()} data-testid="download-start">
          <Download size={15} />
          {months > 1 ? `下載 ${months} 個月` : '下載'}
        </Button>
        <p className="min-w-[220px] flex-1 pb-2 text-xs text-faint">
          每個月分開下載與保存，已經有的月份不會重抓，期間長短沒有限制。檔案大小依商品與月份差很多：EURUSD 每月約 5–7 MB，XAUUSD、BTCUSD 約 40–80 MB，USTEC 行情大的月份可達 350 MB。建立回測時缺少的月份也會自動下載。
        </p>
      </div>
      <p className={cn('tabular mt-2 text-xs', holesOf(spans).length ? 'text-warning' : 'text-faint')} data-testid="download-availability">
        {symbol} 的 Exness 資料：{availabilityText(spans)}，到上個月為止。
        {skipped > 0 ? `所選範圍有 ${skipped} 個月沒有資料，會略過。` : ''}
      </p>

      {error ? (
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

      {busy ? (
        <div className="mt-3 flex flex-col gap-2" role="status" data-testid="download-progress">
          {activities.map((activity) => {
            const view = activityOf(activity)
            return (
              <div key={`${activity.phase}-${activity.symbol}-${activity.month}`}>
                <div className="flex items-baseline justify-between gap-3 text-xs">
                  <span className="text-text">{view.text}</span>
                  {view.fraction !== null ? <span className="tabular text-muted">{Math.floor(view.fraction * 100)}%</span> : null}
                </div>
                <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-elevated" role="progressbar" aria-label={view.text} aria-valuemin={0} aria-valuemax={100} aria-valuenow={view.fraction === null ? undefined : Math.floor(view.fraction * 100)}>
                  {view.fraction === null ? (
                    <div className="h-full w-1/3 animate-pulse rounded-full bg-accent motion-reduce:animate-none" />
                  ) : (
                    <div className="h-full rounded-full bg-accent transition-[width] duration-300" style={{ width: `${view.fraction * 100}%` }} />
                  )}
                </div>
              </div>
            )
          })}
          <p className="text-[11px] text-faint" data-testid="download-queue">
            {waiting > 0 ? `另有 ${waiting} 個月排隊中。` : ''}可以離開這個頁面，下載會繼續；關閉程式會中斷目前的月份，下次開啟會自動接著下載回測需要的月份。
          </p>
        </div>
      ) : null}
      {!busy && lastDone && !start.isError ? (
        <p className="mt-3 flex items-center gap-1.5 text-xs text-profit" role="status" data-testid="download-done">
          <CircleCheck size={14} />
          已下載並匯入到 {lastDone.symbol} {lastDone.month}，可以用來建立回測了。
        </p>
      ) : null}
      {data.failed.map((failure) => (
        <p key={`${failure.symbol}-${failure.month}`} className="mt-2 flex items-center gap-1.5 text-xs text-loss" role="alert" data-testid="download-failed">
          <CircleAlert size={14} />
          {failure.symbol} {failure.month} 沒有完成：{failure.error}
        </p>
      ))}
    </div>
  )
}
