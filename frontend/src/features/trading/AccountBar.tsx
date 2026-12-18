import type { Account } from '@/shared/api/client'
import { cn } from '@/shared/lib/cn'
import { Tooltip } from '@/shared/ui/Tooltip'
import { formatMoney } from './format'

interface AccountBarProps {
  account: Account | undefined
}

function Figure(props: { label: string; english: string; value: string; note?: string; tone?: string; hint: string; testId: string }) {
  return (
    <Tooltip label={props.hint}>
      <div tabIndex={0} className="flex min-w-0 flex-col justify-center gap-0.5 px-4 first:pl-3" data-testid={props.testId}>
        <span className="truncate text-[11px] text-faint">
          {props.label}
          <span className="ml-1.5 hidden text-faint/70 xl:inline">{props.english}</span>
        </span>
        <span className={cn('tabular truncate text-[14px] leading-none font-semibold', props.tone ?? 'text-text')}>
          {props.value}
          {props.note ? <span className="ml-1.5 text-[11px] font-normal text-muted">{props.note}</span> : null}
        </span>
      </div>
    </Tooltip>
  )
}

/** Balance, equity, margin and open risk of the simulated account, in the quote currency. */
export function AccountBar({ account }: AccountBarProps) {
  const value = (amount: string | undefined) => (account ? formatMoney(amount) : '—')
  const riskPct = account?.open_risk_pct
  // A neutral notice, not a limit: several positions add up (spec 04 §2).
  const stacked = account && riskPct !== null && riskPct !== undefined && Number(riskPct) > Number(account.risk_pct) * 2
  return (
    <section
      aria-label="模擬帳戶"
      data-testid="account-bar"
      className="flex h-[52px] shrink-0 items-stretch divide-x divide-border overflow-hidden border-t border-border bg-surface"
    >
      <Figure label="餘額" english="Balance" value={value(account?.balance)} hint="已實現的資金：起始資金加上所有已平倉交易的損益。" testId="account-balance" />
      <Figure label="淨值" english="Equity" value={value(account?.equity)} hint="餘額加上持倉以目前可平倉價格計算的未實現損益。" testId="account-equity" />
      <Figure label="已用保證金" english="Margin" value={value(account?.used_margin)} hint={`持倉占用的保證金，以進場價與 1:${account?.leverage ?? 100} 槓桿計算，持倉期間不變。`} testId="account-margin" />
      <Figure
        label="可用保證金"
        english="Free Margin"
        value={value(account?.free_margin)}
        tone={account && Number(account.free_margin) < 0 ? 'text-loss' : undefined}
        hint="淨值減去已用保證金。不足時無法再開新倉。"
        testId="account-free-margin"
      />
      <Figure
        label="持倉風險"
        english="Open Risk"
        value={value(account?.open_risk)}
        note={riskPct ? `${riskPct}%` : undefined}
        tone={stacked ? 'text-warning' : undefined}
        hint={`所有持倉都打到停損時的虧損（以實際進場價到停損計算），以及它占餘額的比例。每筆單各自以餘額的 ${account?.risk_pct ?? '3'}% 計算，多筆持倉會相加，系統不設總上限。`}
        testId="account-open-risk"
      />
      {account?.new_exposure_blocked ? (
        <p role="alert" className="flex items-center px-4 text-xs text-loss" data-testid="account-blocked">
          淨值已不大於 0，無法再開新倉；既有持倉的停損停利仍會照常處理。
        </p>
      ) : null}
      <p className="ml-auto hidden items-center px-4 text-[11px] whitespace-nowrap text-faint 2xl:flex">
        模擬帳戶 · {account?.currency ?? 'USD'} · 非真實交易
      </p>
    </section>
  )
}
