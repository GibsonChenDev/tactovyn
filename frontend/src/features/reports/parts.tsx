import { ChevronLeft, ChevronRight, ChevronDown, ChevronUp } from 'lucide-react'
import type { ReactNode } from 'react'
import { cn } from '@/shared/lib/cn'
import { IconButton } from '@/shared/ui/IconButton'
import type { Sort } from './reportView'

export function Card({ title, aside, children, className }: { title?: ReactNode; aside?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cn('rounded-lg border border-border bg-surface', className)}>
      {title ? (
        <header className="flex min-h-11 flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-border px-4 py-2">
          <h2 className="text-[13px] font-semibold text-text">{title}</h2>
          {aside}
        </header>
      ) : null}
      {children}
    </section>
  )
}

/** One headline number. `detail` says what it is made of, so no figure stands without its count. */
export function Kpi({ label, value, detail, tone, testId }: { label: string; value: ReactNode; detail?: ReactNode; tone?: string; testId?: string }) {
  return (
    <div className="min-w-0 rounded-lg border border-border bg-surface px-4 py-3" data-testid={testId}>
      <p className="truncate text-xs text-muted">{label}</p>
      <p className={cn('tabular mt-1 truncate text-[22px] leading-7 font-semibold tracking-[-0.01em]', tone ?? 'text-text')}>{value}</p>
      <p className="tabular mt-0.5 truncate text-[11px] text-faint">{detail ?? '\u00a0'}</p>
    </div>
  )
}

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-border/60 py-2">
      <dt className="text-xs text-muted">
        {label}
        {hint ? <span className="ml-1.5 text-faint">{hint}</span> : null}
      </dt>
      <dd className="tabular text-[13px] font-medium whitespace-nowrap text-text">{value}</dd>
    </div>
  )
}

export const th = 'px-3 py-2 text-left text-[11px] font-medium whitespace-nowrap text-faint'
export const td = 'px-3 py-2 whitespace-nowrap'

interface SortHeaderProps<K extends string> {
  label: string
  sortKey: K
  sort: Sort<K>
  onSort: (key: K) => void
  align?: 'left' | 'right'
}

export function SortHeader<K extends string>({ label, sortKey, sort, onSort, align = 'right' }: SortHeaderProps<K>) {
  const active = sort.key === sortKey
  return (
    <th className={cn(th, align === 'right' && 'text-right')} aria-sort={active ? (sort.descending ? 'descending' : 'ascending') : 'none'}>
      <button
        type="button"
        onClick={() => onSort(sortKey)}
        className={cn('inline-flex items-center gap-0.5 rounded-sm hover:text-text', active && 'text-text')}
        data-testid={`sort-${sortKey}`}
      >
        {label}
        {active ? sort.descending ? <ChevronDown size={12} /> : <ChevronUp size={12} /> : <span className="w-3" />}
      </button>
    </th>
  )
}

export function Pager({ page, pages, total, onPage }: { page: number; pages: number; total: number; onPage: (page: number) => void }) {
  return (
    <div className="tabular flex items-center justify-between border-t border-border px-3 py-1.5 text-xs text-muted">
      <span data-testid="pager-total">共 {total} 筆</span>
      {pages > 1 ? (
        <span className="flex items-center gap-1">
          <IconButton label="上一頁" className="size-7" disabled={page === 0} onClick={() => onPage(page - 1)}>
            <ChevronLeft size={15} />
          </IconButton>
          <span data-testid="pager-page">
            第 {page + 1}／{pages} 頁
          </span>
          <IconButton label="下一頁" className="size-7" disabled={page >= pages - 1} onClick={() => onPage(page + 1)} data-testid="pager-next">
            <ChevronRight size={15} />
          </IconButton>
        </span>
      ) : null}
    </div>
  )
}

export function Empty({ children, testId }: { children: ReactNode; testId?: string }) {
  return (
    <p className="px-4 py-10 text-center text-[13px] text-muted" data-testid={testId}>
      {children}
    </p>
  )
}
