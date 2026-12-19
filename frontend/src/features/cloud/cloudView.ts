import type { CloudReport, CloudUpload } from '@/shared/api/client'
import { formatDateTime } from '@/shared/lib/time'

/** The report service this program uploads to unless the user chooses another. */
export const DEFAULT_CLOUD_URL = 'https://tactovyn-reports.onrender.com'

export interface ReportFilters {
  text: string
  symbol: string
  mode: string
  owner: string
}

export const NO_REPORT_FILTERS: ReportFilters = { text: '', symbol: '', mode: '', owner: '' }

export function matchesReport(report: CloudReport, filters: ReportFilters): boolean {
  const text = filters.text.trim().toLowerCase()
  const s = report.summary
  return (
    (!text || s.name.toLowerCase().includes(text)) &&
    (!filters.symbol || s.symbol === filters.symbol) &&
    (!filters.mode || s.mode === filters.mode) &&
    (!filters.owner || report.owner === filters.owner)
  )
}

/** Why the two new passwords cannot be used, in the user's words; null when they can. */
export function newPasswordError(next: string, again: string): string | null {
  if (next.length < 10) return '新密碼至少需要 10 個字元。'
  if (next !== again) return '兩次輸入的新密碼不一致。'
  return null
}

/** One line under the upload button: where the cloud copy stands. */
export function uploadStatusText(upload: CloudUpload | undefined): string | null {
  if (!upload) return null
  const when = formatDateTime(upload.uploaded_at_utc_ms)
  return upload.current ? `已上傳到後台 · ${when}` : `後台是 ${when} 的版本，之後回測有變動，可重新上傳`
}

/** `https://reports.example.com/` → `reports.example.com` */
export function hostOf(url: string): string {
  try {
    return new URL(url).host
  } catch {
    return url
  }
}
