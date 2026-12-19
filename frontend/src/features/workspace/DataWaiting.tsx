import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CircleAlert, CloudDownload } from 'lucide-react'
import { Link } from 'react-router-dom'
import { dataProgress } from '@/features/sessions/dataView'
import { MODE_LABEL } from '@/features/sessions/labels'
import { api, type BacktestSession } from '@/shared/api/client'
import { Button } from '@/shared/ui/Button'

/**
 * Shown instead of the workspace while a backtest's months are still being downloaded. A manual
 * replay opens when the last month has arrived; an automatic run can be queued now and starts
 * by itself then.
 */
export function DataWaiting({ session }: { session: BacktestSession }) {
  const queryClient = useQueryClient()
  const auto = session.mode === 'AUTO'
  const job = useQuery({ queryKey: ['job', session.id], queryFn: () => api.job(session.id), enabled: auto, staleTime: 0 })
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['session', session.id] })
    void queryClient.invalidateQueries({ queryKey: ['job', session.id] })
    void queryClient.invalidateQueries({ queryKey: ['sessions'] })
  }
  const retry = useMutation({ mutationFn: () => api.retrySessionData(session.id), onSuccess: refresh })
  const queue = useMutation({ mutationFn: () => api.runSession(session.id), onSuccess: refresh })
  const data = session.data
  const progress = dataProgress(data)
  const failed = data.state === 'FAILED'
  const queued = job.data?.job?.state === 'QUEUED'

  return (
    <div className="flex h-full flex-col items-center justify-center px-6" data-testid="data-waiting" data-state={data.state}>
      <div className="w-full max-w-[520px] rounded-lg border border-border bg-surface p-6">
        <div className="flex items-center gap-2 text-[15px] font-semibold text-text">
          {failed ? <CircleAlert size={18} className="text-loss" /> : <CloudDownload size={18} className="text-accent" />}
          {failed ? '行情資料沒有下載完成' : '正在準備行情資料'}
        </div>
        <p className="mt-1 text-[13px] text-muted">
          {session.symbol} {MODE_LABEL[session.mode]} · {session.config.start_date} – {session.config.end_date}
        </p>
        <p className={failed ? 'mt-4 text-[13px] text-loss' : 'mt-4 text-[13px] text-text'} role={failed ? 'alert' : 'status'} data-testid="data-waiting-text">
          {progress.text}
        </p>
        <div
          className="mt-2 h-1.5 overflow-hidden rounded-full bg-elevated"
          role="progressbar"
          aria-label="資料準備進度"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.floor(progress.fraction * 100)}
        >
          <div className={failed ? 'h-full rounded-full bg-loss' : 'h-full rounded-full bg-accent transition-[width] duration-300'} style={{ width: `${progress.fraction * 100}%` }} />
        </div>
        <p className="mt-3 text-xs leading-relaxed text-faint">
          {auto
            ? queued
              ? '已排入執行。所有月份到齊後會自動開始，不需要停在這個頁面。'
              : '自動回測要等所有月份到齊才能執行，這樣結果才完整、可重現。可以先排入執行，資料到齊後會自動開始。'
            : '所有月份到齊後就能開始播放。可以先離開這個頁面，下載會在背景繼續。'}
        </p>
        <div className="mt-4 flex items-center gap-3">
          {failed ? (
            <Button variant="primary" onClick={() => retry.mutate()} disabled={retry.isPending} data-testid="data-retry">
              重新下載
            </Button>
          ) : null}
          {auto && !queued ? (
            <Button variant={failed ? 'secondary' : 'primary'} onClick={() => queue.mutate()} disabled={queue.isPending} data-testid="data-queue-run">
              資料到齊後自動執行
            </Button>
          ) : null}
          <Link to="/" className="text-[13px] text-accent hover:underline">
            回到回測列表
          </Link>
        </div>
        {retry.isError || queue.isError ? (
          <p className="mt-2 text-xs text-loss" role="alert">
            {(retry.error ?? queue.error)?.message}
          </p>
        ) : null}
      </div>
    </div>
  )
}
