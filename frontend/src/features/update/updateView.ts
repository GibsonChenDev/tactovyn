import type { UpdateStatus } from '@/shared/api/client'

/** States in which the answer is about to change, so the page asks again soon. */
export function isSettling(state: UpdateStatus['state']): boolean {
  return state === 'IDLE' || state === 'CHECKING' || state === 'DOWNLOADING'
}

/** One line that says where the update stands, for the settings page. */
export function describeUpdate(status: UpdateStatus): string {
  switch (status.state) {
    case 'OFF':
      return '這個版本不會自動更新。'
    case 'IDLE':
    case 'CHECKING':
      return '正在檢查有沒有新版本…'
    case 'CURRENT':
      return '已經是最新版本。'
    case 'DOWNLOADING': {
      const share = status.progress === null ? '' : ` ${Math.floor(status.progress * 100)}%`
      return `正在下載 ${status.latest ?? '新版本'}${share}，可以繼續使用。`
    }
    case 'READY':
      return `${status.latest ?? '新版本'} 已下載，重新啟動後生效。`
    case 'MANUAL':
      return status.message ?? `有新版本 ${status.latest ?? ''}，請手動下載。`
    case 'FAILED':
      return status.message ?? '無法檢查更新。'
  }
}
