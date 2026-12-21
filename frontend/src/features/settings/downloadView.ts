import type { DataActivity, DataDownloadStatus, MonthSpan } from '@/shared/api/client'
import { spansText } from '@/shared/lib/instruments'

export const DATA_DOWNLOAD_KEY = ['data-download'] as const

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

/** Why the form cannot be sent, in the user's words; null when it can. There is no limit on
 * the number of months: each month is downloaded and imported on its own. `spans` are the
 * months Exness has for the symbol; months of the range it never published are skipped. */
export function rangeError(first: string, last: string, today: Date, symbol: string, spans: MonthSpan[]): string | null {
  if (!/^\d{4}-\d{2}$/.test(first) || !/^\d{4}-\d{2}$/.test(last)) return '請選擇起始與結束月份。'
  if (first > last) return '起始月份不能晚於結束月份。'
  if (last >= monthOf(today)) return 'Exness 只提供已經結束的月份，請選到上個月為止。'
  if (!spans.length) return `${symbol} 沒有可以下載的 Exness 資料。`
  if (!availableMonths(first, last, spans)) return `${symbol} 在這段期間沒有資料。有資料的期間：${spansText(spans)}。`
  return null
}

/** How many months of `first`..`last` Exness has. */
export function availableMonths(first: string, last: string, spans: MonthSpan[]): number {
  return spans.reduce((count, span) => {
    const from = first > span.first ? first : span.first
    const to = last < span.last ? last : span.last
    return from <= to ? count + monthCount(from, to) : count
  }, 0)
}

const MB = 1024 * 1024

export function sizeText(done: number | null, total: number | null): string {
  if (done === null) return ''
  return total ? `${(done / MB).toFixed(1)}／${(total / MB).toFixed(1)} MB` : `已下載 ${(done / MB).toFixed(1)} MB`
}

/** One line for what is happening to a month now, and its measured share (0–1, or null). */
export function activityOf(activity: DataActivity): { text: string; fraction: number | null } {
  const name = `${activity.symbol} ${activity.month}`
  if (activity.phase === 'IMPORTING') return { text: `${name}：檢查並轉成回測用的格式…`, fraction: null }
  const size = sizeText(activity.bytes_done, activity.bytes_total)
  return {
    text: `${name}：下載中${size ? `（${size}）` : ''}`,
    fraction: activity.bytes_total ? activity.bytes_done / activity.bytes_total : null,
  }
}

/** Whether anything is still on its way. */
export function isBusy(status: DataDownloadStatus | undefined): boolean {
  return Boolean(status && (status.queued.length || status.downloading || status.importing))
}
