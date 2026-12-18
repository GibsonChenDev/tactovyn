import { Database, FlaskConical, TriangleAlert } from 'lucide-react'
import type { Dataset } from '@/shared/api/client'
import { cn } from '@/shared/lib/cn'
import { Tooltip } from './Tooltip'

const badge = 'inline-flex h-6 shrink-0 items-center gap-1 rounded-sm border px-1.5 text-[11px] whitespace-nowrap'

/** Shown wherever a provisional strategy appears; it must never be hidden (spec 03 §6). */
export function ProvisionalBadge({ className }: { className?: string }) {
  return (
    <Tooltip label="這個策略是依簡述訂出的暫定候選規則，尚未經客戶校準。結果只供研究，不代表已驗證的績效或交易建議。">
      <span
        tabIndex={0}
        data-testid="provisional-badge"
        className={cn(badge, 'border-warning/40 bg-warning-soft font-medium text-warning', className)}
      >
        <TriangleAlert size={12} />
        未校準
      </span>
    </Tooltip>
  )
}

export function DataBadge({ dataset }: { dataset: Pick<Dataset, 'synthetic' | 'provider'> }) {
  if (dataset.synthetic) {
    return (
      <Tooltip label="這是程式產生的合成資料，不是真實行情，只用於開發與介面驗收。任何結果都不代表市場表現。">
        <span tabIndex={0} data-testid="synthetic-badge" className={cn(badge, 'border-warning/40 bg-warning-soft font-medium text-warning')}>
          <FlaskConical size={12} />
          合成資料 SYNTHETIC
        </span>
      </Tooltip>
    )
  }
  return (
    <Tooltip label={`真實歷史報價，來源 ${dataset.provider}。Exness 說明此資料僅供參考，不對應單一交易伺服器。`}>
      <span tabIndex={0} data-testid="provider-badge" className={cn(badge, 'border-border text-muted')}>
        <Database size={12} />
        {dataset.provider} Tick History
      </span>
    </Tooltip>
  )
}
