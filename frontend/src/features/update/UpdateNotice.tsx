import { ArrowUpCircle } from 'lucide-react'
import { Button } from '@/shared/ui/Button'
import { IconButton } from '@/shared/ui/IconButton'
import { useRestartToUpdate, useUpdate } from './useUpdate'

/** Sidebar: says a newer version is downloaded and waiting. Shows nothing otherwise. */
export function UpdateNotice() {
  const status = useUpdate().data
  const restart = useRestartToUpdate()
  if (status?.state !== 'READY') return null
  const busy = restart.isPending || restart.isSuccess
  return (
    <div className="border-t border-border p-2" data-testid="update-notice">
      <div className="hidden rounded-md border border-border bg-elevated p-3 xl:block">
        <p className="text-[13px] font-medium text-text">新版本 {status.latest} 已下載</p>
        <p className="mt-0.5 text-xs text-muted">重新啟動後生效，資料與回測紀錄都會保留。</p>
        <Button
          variant="primary"
          size="sm"
          className="mt-2.5 w-full"
          onClick={() => restart.mutate()}
          disabled={busy}
          data-testid="update-restart"
        >
          {busy ? '正在重新啟動…' : '重新啟動並更新'}
        </Button>
        {restart.isError ? (
          <p role="alert" className="mt-2 text-xs text-loss">
            {restart.error.message}
          </p>
        ) : null}
      </div>
      <div className="flex justify-center xl:hidden">
        <IconButton
          label={restart.isError ? restart.error.message : `新版本 ${status.latest} 已下載，重新啟動並更新`}
          onClick={() => restart.mutate()}
          disabled={busy}
          tooltipSide="right"
          className="text-primary"
        >
          <ArrowUpCircle size={17} />
        </IconButton>
      </div>
    </div>
  )
}
