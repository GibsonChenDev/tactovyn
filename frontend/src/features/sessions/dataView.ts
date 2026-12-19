import type { SessionData } from '@/shared/api/client'

const MB = 1024 * 1024

/** Short text for a session whose data is not all here yet; null once it is. */
export function dataBadge(data: SessionData): string | null {
  if (data.state === 'READY') return null
  if (data.state === 'FAILED') return '資料下載失敗'
  return `下載資料 ${data.months_ready}/${data.months}`
}

/** A sentence about where the session's data stands, and its measured share (0–1). */
export function dataProgress(data: SessionData): { text: string; fraction: number } {
  const within = data.phase === 'IMPORTING' ? 0.5 : data.bytes_total && data.bytes_done !== null ? data.bytes_done / data.bytes_total / 2 : 0
  const fraction = data.months ? Math.min(1, (data.months_ready + within) / data.months) : 0
  if (data.state === 'READY') return { text: '行情資料已備齊。', fraction: 1 }
  if (data.state === 'FAILED') return { text: data.error ?? '資料下載失敗。', fraction }
  const done = `已備齊 ${data.months_ready}／${data.months} 個月`
  if (!data.month) return { text: `${done}。`, fraction }
  if (data.phase === 'IMPORTING') return { text: `${done}，正在檢查並轉換 ${data.month}…`, fraction }
  if (data.phase === 'DOWNLOADING') {
    const size =
      data.bytes_done === null
        ? ''
        : data.bytes_total
          ? `（${(data.bytes_done / MB).toFixed(1)}／${(data.bytes_total / MB).toFixed(1)} MB）`
          : `（已下載 ${(data.bytes_done / MB).toFixed(1)} MB）`
    return { text: `${done}，正在下載 ${data.month}${size}…`, fraction }
  }
  return { text: `${done}，${data.month} 排隊中…`, fraction }
}

export function anyPending(sessions: { data: SessionData }[] | undefined): boolean {
  return Boolean(sessions?.some((s) => s.data.state === 'PENDING'))
}
