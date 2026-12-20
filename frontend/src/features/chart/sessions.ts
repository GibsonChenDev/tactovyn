/**
 * London / New York session windows (spec 05 §6).
 *
 * A session is 08:00–17:00 in the city's own local time, computed per calendar
 * date with the IANA zone so daylight saving is applied for every historical
 * date. This is a visual convention, not an exchange rule or broker hours.
 */

export type SessionId = 'london' | 'newyork'

export interface SessionDefinition {
  id: SessionId
  label: string
  timeZone: string
  openHour: number
  closeHour: number
}

export const SESSIONS: Record<SessionId, SessionDefinition> = {
  london: { id: 'london', label: 'London', timeZone: 'Europe/London', openHour: 8, closeHour: 17 },
  newyork: { id: 'newyork', label: 'NY', timeZone: 'America/New_York', openHour: 8, closeHour: 17 },
}

export interface SessionWindow {
  session: SessionId
  openUtcMs: number
  closeUtcMs: number
}

const formatters = new Map<string, Intl.DateTimeFormat>()

function partsFormatter(timeZone: string): Intl.DateTimeFormat {
  let formatter = formatters.get(timeZone)
  if (!formatter) {
    formatter = new Intl.DateTimeFormat('en-US', {
      timeZone,
      hourCycle: 'h23',
      year: 'numeric',
      month: 'numeric',
      day: 'numeric',
      hour: 'numeric',
      minute: 'numeric',
      second: 'numeric',
    })
    formatters.set(timeZone, formatter)
  }
  return formatter
}

/** Offset of `timeZone` from UTC at the instant `utcMs`, in milliseconds. */
export function zoneOffsetMs(utcMs: number, timeZone: string): number {
  const fields: Record<string, number> = {}
  for (const part of partsFormatter(timeZone).formatToParts(new Date(utcMs))) {
    if (part.type !== 'literal') fields[part.type] = Number(part.value)
  }
  const asUtc = Date.UTC(
    fields.year ?? 0,
    (fields.month ?? 1) - 1,
    fields.day ?? 1,
    fields.hour ?? 0,
    fields.minute ?? 0,
    fields.second ?? 0,
  )
  return asUtc - Math.floor(utcMs / 1000) * 1000
}

/** UTC instant of a wall-clock time in `timeZone`. `month` is 1-based. */
export function zonedTimeToUtcMs(
  year: number,
  month: number,
  day: number,
  hour: number,
  timeZone: string,
): number {
  const wallAsUtc = Date.UTC(year, month - 1, day, hour)
  const firstGuess = wallAsUtc - zoneOffsetMs(wallAsUtc, timeZone)
  // Re-evaluate at the guess: the offset may differ across a DST change.
  return wallAsUtc - zoneOffsetMs(firstGuess, timeZone)
}

const DAY_MS = 86_400_000

/** Session windows that intersect `[fromUtcMs, toUtcMs]`. Local weekends are skipped. */
export function sessionWindows(
  definition: SessionDefinition,
  fromUtcMs: number,
  toUtcMs: number,
): SessionWindow[] {
  const windows: SessionWindow[] = []
  // Walk civil dates with a one-day margin either side to cover any zone offset.
  const firstDay = Math.floor(fromUtcMs / DAY_MS) - 1
  const lastDay = Math.floor(toUtcMs / DAY_MS) + 1
  for (let dayIndex = firstDay; dayIndex <= lastDay; dayIndex++) {
    const date = new Date(dayIndex * DAY_MS)
    const weekday = date.getUTCDay()
    if (weekday === 0 || weekday === 6) continue
    const year = date.getUTCFullYear()
    const month = date.getUTCMonth() + 1
    const day = date.getUTCDate()
    const openUtcMs = zonedTimeToUtcMs(year, month, day, definition.openHour, definition.timeZone)
    const closeUtcMs = zonedTimeToUtcMs(year, month, day, definition.closeHour, definition.timeZone)
    if (closeUtcMs < fromUtcMs || openUtcMs > toUtcMs) continue
    windows.push({ session: definition.id, openUtcMs, closeUtcMs })
  }
  return windows
}

/**
 * Position of `utcMs` on a bar series, in bars: 3.25 is a quarter of the way through
 * bar 3. Bars are `barMs` long and sorted by open time. A time before the first bar is
 * 0; a time in a data gap (weekend, holiday, the replay's unseen future) sits at the
 * right edge of the last bar before it. On 4H a London open at 07:00 UTC lands three
 * quarters into the 04:00 bar instead of being rounded to a bar boundary.
 */
export function barPosition(openTimes: readonly number[], barMs: number, utcMs: number): number {
  let lo = 0
  let hi = openTimes.length
  while (lo < hi) {
    const mid = (lo + hi) >>> 1
    if ((openTimes[mid] ?? 0) <= utcMs) lo = mid + 1
    else hi = mid
  }
  const index = lo - 1 // last bar that opened at or before utcMs
  if (index < 0) return 0
  const into = (utcMs - (openTimes[index] ?? 0)) / barMs
  return index + Math.min(1, Math.max(0, into))
}
