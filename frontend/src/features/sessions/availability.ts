/** Geometry of the data-availability bar: where spans, downloaded months and the chosen
 * period sit on one time axis. Positions are fractions of the axis (0–1). No UI here. */
import type { Dataset, MonthSpan } from '@/shared/api/client'
import { monthsBetween, shiftMonth } from '@/shared/lib/instruments'

export interface Axis {
  /** First month on the axis, a January. */
  first: string
  /** Number of months on the axis. */
  months: number
}

export interface Segment {
  left: number
  width: number
}

/** One axis for every symbol, so that switching symbol shows how their histories differ:
 * from January of the earliest year any symbol has, to the latest month any has. */
export function axisFor(allSpans: MonthSpan[]): Axis | null {
  if (!allSpans.length) return null
  const first = `${allSpans.map((s) => s.first).sort()[0]!.slice(0, 4)}-01`
  const last = allSpans.map((s) => s.last).sort().at(-1)!
  return { first, months: monthsBetween(first, last) }
}

function monthSegment(axis: Axis, first: string, last: string): Segment {
  return { left: (monthsBetween(axis.first, first) - 1) / axis.months, width: monthsBetween(first, last) / axis.months }
}

export function spanSegments(axis: Axis, spans: MonthSpan[]): Segment[] {
  return spans.map((span) => monthSegment(axis, span.first, span.last))
}

/** Months of the symbol already on this computer, as `YYYY-MM`, in order. */
export function storedMonths(datasets: Dataset[], symbol: string): string[] {
  const pattern = new RegExp(`^exness-${symbol.toLowerCase()}-(\\d{4})(\\d{2})$`)
  return datasets
    .map((d) => pattern.exec(d.id))
    .filter((match) => match !== null)
    .map((match) => `${match[1]}-${match[2]}`)
    .sort()
}

/** Runs of consecutive months, each as one segment. */
export function storedSegments(axis: Axis, months: string[]): Segment[] {
  const runs: [string, string][] = []
  for (const month of months) {
    const run = runs.at(-1)
    if (run && shiftMonth(run[1], 1) === month) run[1] = month
    else runs.push([month, month])
  }
  return runs.map(([first, last]) => monthSegment(axis, first, last))
}

function dateFraction(axis: Axis, date: string, endOfDay: boolean): number {
  const month = date.slice(0, 7)
  const day = Number(date.slice(8, 10))
  const daysInMonth = new Date(Date.UTC(Number(month.slice(0, 4)), Number(month.slice(5, 7)), 0)).getUTCDate()
  return (monthsBetween(axis.first, month) - 1 + (day - (endOfDay ? 0 : 1)) / daysInMonth) / axis.months
}

/** The chosen period; null when the dates are missing, reversed or off the axis. */
export function periodSegment(axis: Axis, startDate: string, endDate: string): Segment | null {
  if (!startDate || !endDate || endDate < startDate) return null
  const left = dateFraction(axis, startDate, false)
  const right = dateFraction(axis, endDate, true)
  if (left < 0 || right > 1) return null
  return { left, width: right - left }
}

/** Years to label under the axis: every year, or every second one when there are many. */
export function yearTicks(axis: Axis): { year: string; left: number }[] {
  const firstYear = Number(axis.first.slice(0, 4))
  const years = Math.ceil(axis.months / 12)
  const step = years > 8 ? 2 : 1
  const ticks = []
  for (let offset = 0; offset < years; offset += step) {
    ticks.push({ year: String(firstYear + offset), left: (offset * 12) / axis.months })
  }
  return ticks
}
