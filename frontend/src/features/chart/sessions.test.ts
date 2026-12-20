import { describe, expect, it } from 'vitest'
import { barPosition, SESSIONS, sessionWindows, zonedTimeToUtcMs } from './sessions'

const utc = (text: string) => Date.parse(`${text}Z`)
const iso = (ms: number) => new Date(ms).toISOString().slice(0, 16)

describe('zonedTimeToUtcMs', () => {
  it('uses GMT in winter and BST in summer for London', () => {
    expect(iso(zonedTimeToUtcMs(2025, 1, 15, 8, 'Europe/London'))).toBe('2025-01-15T08:00')
    expect(iso(zonedTimeToUtcMs(2025, 7, 15, 8, 'Europe/London'))).toBe('2025-07-15T07:00')
  })

  it('uses EST in winter and EDT in summer for New York', () => {
    expect(iso(zonedTimeToUtcMs(2025, 1, 15, 8, 'America/New_York'))).toBe('2025-01-15T13:00')
    expect(iso(zonedTimeToUtcMs(2025, 7, 15, 8, 'America/New_York'))).toBe('2025-07-15T12:00')
  })
})

describe('sessionWindows', () => {
  // In March 2025 the US switched on the 9th and the UK on the 30th: for three weeks
  // New York opens one hour earlier in UTC while London has not moved.
  it('handles the weeks where the US and UK DST dates differ', () => {
    const before = utc('2025-03-07T00:00')
    const between = utc('2025-03-14T00:00')
    const after = utc('2025-03-31T00:00')
    const day = 86_400_000 - 1

    const ny = (from: number) => sessionWindows(SESSIONS.newyork, from, from + day)
    const london = (from: number) => sessionWindows(SESSIONS.london, from, from + day)

    expect(ny(before).map((w) => [iso(w.openUtcMs), iso(w.closeUtcMs)])).toEqual([
      ['2025-03-07T13:00', '2025-03-07T22:00'],
    ])
    expect(london(before).map((w) => [iso(w.openUtcMs), iso(w.closeUtcMs)])).toEqual([
      ['2025-03-07T08:00', '2025-03-07T17:00'],
    ])
    expect(ny(between).map((w) => [iso(w.openUtcMs), iso(w.closeUtcMs)])).toEqual([
      ['2025-03-14T12:00', '2025-03-14T21:00'],
    ])
    expect(london(between).map((w) => [iso(w.openUtcMs), iso(w.closeUtcMs)])).toEqual([
      ['2025-03-14T08:00', '2025-03-14T17:00'],
    ])
    expect(ny(after).map((w) => [iso(w.openUtcMs), iso(w.closeUtcMs)])).toEqual([
      ['2025-03-31T12:00', '2025-03-31T21:00'],
    ])
    expect(london(after).map((w) => [iso(w.openUtcMs), iso(w.closeUtcMs)])).toEqual([
      ['2025-03-31T07:00', '2025-03-31T16:00'],
    ])
  })

  it('skips weekends and returns one window per weekday', () => {
    const windows = sessionWindows(SESSIONS.london, utc('2025-03-03T00:00'), utc('2025-03-09T23:59'))
    expect(windows.map((w) => iso(w.openUtcMs).slice(0, 10))).toEqual([
      '2025-03-03',
      '2025-03-04',
      '2025-03-05',
      '2025-03-06',
      '2025-03-07',
    ])
  })

  it('includes a session that is only partly inside the range', () => {
    const windows = sessionWindows(SESSIONS.newyork, utc('2025-03-05T20:00'), utc('2025-03-05T20:30'))
    expect(windows).toHaveLength(1)
    expect(iso(windows[0]!.openUtcMs)).toBe('2025-03-05T13:00')
  })
})

describe('barPosition', () => {
  const H = 3_600_000
  const fourHour = [0, 4, 8, 12, 16, 20].map((h) => utc('2025-07-15T00:00') + h * H)

  it('places a time inside a 4H bar by how much of the bar has passed', () => {
    // London opens 07:00 UTC in summer: three quarters into the 04:00 bar.
    expect(barPosition(fourHour, 4 * H, utc('2025-07-15T07:00'))).toBe(1.75)
    // and closes 16:00 UTC: exactly the start of the 16:00 bar.
    expect(barPosition(fourHour, 4 * H, utc('2025-07-15T16:00'))).toBe(4)
  })

  it('keeps hourly bars on whole positions', () => {
    const hourly = [7, 8, 9].map((h) => utc('2025-07-15T00:00') + h * H)
    expect(barPosition(hourly, H, utc('2025-07-15T08:00'))).toBe(1)
  })

  it('clamps before the first bar and inside data gaps', () => {
    expect(barPosition(fourHour, 4 * H, utc('2025-07-14T12:00'))).toBe(0)
    expect(barPosition(fourHour, 4 * H, utc('2025-07-16T09:00'))).toBe(6) // after the last bar
    const gap = [utc('2025-07-15T00:00'), utc('2025-07-15T12:00')]
    expect(barPosition(gap, 4 * H, utc('2025-07-15T07:00'))).toBe(1) // edge of the bar before the gap
  })
})
