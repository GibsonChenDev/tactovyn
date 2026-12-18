import type { DataDownload } from '@/shared/api/client'

/** `2026-12` for a date, in the user's calendar. */
export function monthOf(date: Date): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}`
}

export function addMonths(month: string, delta: number): string {
  const [year = 0, index = 1] = month.split('-').map(Number)
  return monthOf(new Date(year, index - 1 + delta, 1))
}

export function monthCount(first: string, last: string): number {
  const [fy = 0, fm = 0] = first.split('-').map(Number)
  const [ly = 0, lm = 0] = last.split('-').map(Number)
  return (ly - fy) * 12 + (lm - fm) + 1
}

/** Why the form cannot be sent, in the user's words; null when it can. */
export function rangeError(first: string, last: string, today: Date, maxMonths: number): string | null {
  if (!/^\d{4}-\d{2}$/.test(first) || !/^\d{4}-\d{2}$/.test(last)) return '請選擇起始與結束月份。'
  if (first > last) return '起始月份不能晚於結束月份。'
  if (last >= monthOf(today)) return 'Exness 只提供已經結束的月份，請選到上個月為止。'
  if (monthCount(first, last) > maxMonths) return `一次最多下載 ${maxMonths} 個月；更長的期間請分成幾次。`
  return null
}

const MB = 1024 * 1024

/** What the download is doing now, and how far along it measurably is (0–1, or null). */
export function progressOf(download: DataDownload): { text: string; fraction: number | null } {
  if (download.phase === null || download.months === null || download.month_index === null) {
    return { text: '準備中…', fraction: null }
  }
  if (download.phase === 'IMPORTING') {
    return { text: '下載完成，正在檢查與匯入（大約需要一到數分鐘）…', fraction: null }
  }
  const size =
    download.bytes_done === null
      ? ''
      : download.bytes_total
        ? `，${(download.bytes_done / MB).toFixed(1)}／${(download.bytes_total / MB).toFixed(1)} MB`
        : `，已下載 ${(download.bytes_done / MB).toFixed(1)} MB`
  const within = download.bytes_total && download.bytes_done !== null ? download.bytes_done / download.bytes_total : 0
  // With one month and no stated size there is nothing to measure against.
  const measurable = Boolean(download.bytes_total) || download.months > 1
  return {
    text: `下載 ${download.month}（第 ${download.month_index}／${download.months} 個月${size}）`,
    fraction: measurable ? (download.month_index - 1 + within) / download.months : null,
  }
}
