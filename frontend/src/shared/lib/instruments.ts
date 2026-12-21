/** Instruments as the interface groups and describes them. No UI here. */
import type { Instrument, InstrumentCategory, MonthSpan } from '@/shared/api/client'

export const CATEGORY_ORDER: InstrumentCategory[] = ['FOREX', 'METAL', 'CRYPTO', 'FUTURES']

export const CATEGORY_LABEL: Record<InstrumentCategory, string> = {
  FOREX: '外匯',
  METAL: '貴金屬',
  CRYPTO: '虛擬貨幣',
  FUTURES: '期貨',
}

export interface InstrumentGroup {
  category: InstrumentCategory
  label: string
  instruments: Instrument[]
}

/** Instruments by category, in the fixed category order; empty categories are left out. */
export function groupInstruments(instruments: Instrument[]): InstrumentGroup[] {
  return CATEGORY_ORDER.map((category) => ({
    category,
    label: CATEGORY_LABEL[category],
    instruments: instruments.filter((i) => i.category === category),
  })).filter((group) => group.instruments.length > 0)
}

export function shiftMonth(month: string, delta: number): string {
  const [year = 0, index = 1] = month.split('-').map(Number)
  return new Date(Date.UTC(year, index - 1 + delta, 1)).toISOString().slice(0, 7)
}

/** Whole months from `first` to `last`, both included. */
export function monthsBetween(first: string, last: string): number {
  const [fy = 0, fm = 0] = first.split('-').map(Number)
  const [ly = 0, lm = 0] = last.split('-').map(Number)
  return (ly - fy) * 12 + (lm - fm) + 1
}

/** The months between consecutive spans: periods the source never published. */
export function holesOf(spans: MonthSpan[]): MonthSpan[] {
  return spans.slice(1).map((span, index) => ({
    first: shiftMonth(spans[index]!.last, 1),
    last: shiftMonth(span.first, -1),
  }))
}

export function spanOf(spans: MonthSpan[], month: string): MonthSpan | undefined {
  return spans.find((span) => span.first <= month && month <= span.last)
}

/** "2021-10 至 2024-07、2025-10 至 2026-11". */
export function spansText(spans: MonthSpan[]): string {
  return spans.map((span) => `${span.first} 至 ${span.last}`).join('、')
}

/** Short form for a list row: "2017-10 起", with the hole named when there is one. */
export function availabilityText(spans: MonthSpan[]): string {
  const first = spans[0]
  if (!first) return '沒有可下載的資料'
  const holes = holesOf(spans)
  return `${first.first} 起${holes.length ? `，缺 ${holes.map((h) => `${h.first} 至 ${h.last}`).join('、')}` : ''}`
}
