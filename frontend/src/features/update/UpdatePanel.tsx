import { Button } from '@/shared/ui/Button'
import { describeUpdate, isSettling } from './updateView'
import { useCheckUpdate, useRestartToUpdate, useUpdate } from './useUpdate'

/** Settings: the installed version, where its update stands, and what can be done about it. */
export function UpdatePanel() {
  const update = useUpdate()
  const check = useCheckUpdate()
  const restart = useRestartToUpdate()

  if (update.isPending) return <p className="px-4 py-6 text-center text-[13px] text-muted">載入中…</p>
  if (update.isError) return <p className="px-4 py-6 text-center text-[13px] text-muted">無法載入：{update.error.message}</p>

  const status = update.data
  const restarting = restart.isPending || restart.isSuccess
  const problem = restart.isError ? restart.error.message : check.isError ? check.error.message : null
  return (
    <div className="flex items-center justify-between gap-6 px-4 py-3" data-testid="update-panel">
      <div className="min-w-0">
        <p className="text-[13px] text-text">
          目前版本 <span className="font-medium tabular-nums" data-testid="update-current">{status.current}</span>
          {status.just_updated ? <span className="ml-2 text-xs text-profit">剛完成更新</span> : null}
        </p>
        <p className="mt-0.5 text-xs text-faint" data-testid="update-status">
          {describeUpdate(status)}
        </p>
        {status.state === 'MANUAL' && status.page_url ? (
          <a
            href={status.page_url}
            target="_blank"
            rel="noreferrer"
            className="mt-1 inline-block text-xs break-all text-primary underline-offset-2 hover:underline"
          >
            {status.page_url}
          </a>
        ) : null}
        {problem ? (
          <p role="alert" className="mt-1 text-xs text-loss">
            {problem}
          </p>
        ) : null}
      </div>
      {status.state === 'READY' ? (
        <Button variant="primary" onClick={() => restart.mutate()} disabled={restarting} data-testid="update-restart-settings">
          {restarting ? '正在重新啟動…' : '重新啟動並更新'}
        </Button>
      ) : status.state === 'OFF' ? null : (
        <Button onClick={() => check.mutate()} disabled={check.isPending || isSettling(status.state)} data-testid="update-check">
          檢查更新
        </Button>
      )}
    </div>
  )
}
