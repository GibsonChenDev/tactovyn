import { CircleAlert, History, Play, RotateCcw, Square } from 'lucide-react'
import type { BacktestSession } from '@/shared/api/client'
import { formatDateTime } from '@/shared/lib/time'
import { Button } from '@/shared/ui/Button'
import { policyText } from './policyText'
import type { AutoRun } from './useAutoJob'

interface AutoRunBarProps {
  session: BacktestSession
  run: AutoRun
}

/** Start, progress, cancel and outcome of an automatic backtest, above the charts. */
export function AutoRunBar({ session, run }: AutoRunBarProps) {
  const { job } = run
  const config = session.config
  const policy = policyText(config)
  const shell = 'flex min-h-11 shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-b border-border bg-bg px-3 py-1.5 text-xs'

  if (job === undefined) {
    return (
      <div className={shell} data-testid="auto-run" data-state="LOADING">
        <span className="text-muted">{run.error ? `無法讀取執行狀態：${run.error}` : '讀取執行狀態中…'}</span>
      </div>
    )
  }

  const notice = run.error ? (
    <span role="alert" className="text-loss" data-testid="auto-error">
      {run.error}
    </span>
  ) : null

  if (job === null) {
    return (
      <div className={shell} data-testid="auto-run" data-state="NONE">
        <Button variant="primary" size="sm" onClick={run.start} disabled={run.busy} data-testid="auto-start">
          <Play size={13} />
          開始執行
        </Button>
        <span className="text-text">尚未執行</span>
        <span className="text-muted">
          會依策略訊號自動下單，跑完 {config.start_date} 至 {config.end_date}。圖表目前只有起日之前的歷史。
        </span>
        <span className="tabular text-faint" data-testid="auto-policy">
          {policy}
        </span>
        {notice}
      </div>
    )
  }

  if (job.state === 'QUEUED' || job.state === 'RUNNING') {
    const cancelling = job.cancel_requested
    return (
      <div className={shell} data-testid="auto-run" data-state={job.state}>
        <span className="font-medium text-text" data-testid="auto-status">
          {cancelling ? '正在取消…' : job.state === 'QUEUED' ? '排隊中，等待開始' : '執行中'}
        </span>
        <div
          role="progressbar"
          aria-label="自動回測進度"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={job.progress_pct}
          className="h-1.5 w-48 overflow-hidden rounded-full bg-elevated"
        >
          <div className="h-full rounded-full bg-accent transition-[width] duration-300" style={{ width: `${job.progress_pct}%` }} />
        </div>
        <span className="tabular text-muted" data-testid="auto-progress">
          {job.progress_pct.toFixed(1)}% · 已處理到 {formatDateTime(job.progress_utc_ms)}
        </span>
        <span className="text-faint">可以離開這個頁面，執行不會中斷。</span>
        <Button variant="danger" size="sm" className="ml-auto" onClick={run.cancel} disabled={run.busy || cancelling} data-testid="auto-cancel">
          <Square size={12} />
          取消執行
        </Button>
        {notice}
      </div>
    )
  }

  if (job.state === 'COMPLETED') {
    return (
      <div className={shell} data-testid="auto-run" data-state="COMPLETED">
        <span className="inline-flex items-center gap-1.5 rounded-sm bg-accent-soft px-1.5 py-0.5 font-medium text-accent">
          <History size={13} />
          歷史結果
        </span>
        <span className="text-text">
          已跑完 {config.start_date} 至 {config.end_date}
        </span>
        {job.finished_at ? <span className="tabular text-muted">完成於 {formatDateTime(job.finished_at)}</span> : null}
        <span className="tabular text-faint" data-testid="auto-policy">
          {policy}
        </span>
        <span className="text-faint">結果固定不變；要換設定請建立新的回測。</span>
      </div>
    )
  }

  const failed = job.state === 'FAILED'
  return (
    <div className={shell} data-testid="auto-run" data-state={job.state}>
      <span className={failed ? 'inline-flex items-center gap-1.5 font-medium text-loss' : 'font-medium text-text'} data-testid="auto-status">
        {failed ? <CircleAlert size={14} /> : null}
        {failed ? '執行失敗' : '已取消'}
      </span>
      <span className="text-muted" data-testid="auto-outcome">
        {failed ? (job.error_message ?? '執行沒有完成。') : '這次執行在完成前被取消。'}
        沒有產生任何結果，圖表仍只有起日之前的歷史。
      </span>
      <Button variant="primary" size="sm" onClick={run.start} disabled={run.busy} data-testid="auto-start">
        <RotateCcw size={13} />
        重新執行
      </Button>
      <span className="tabular text-faint">第 {job.attempt} 次執行</span>
      {notice}
    </div>
  )
}
