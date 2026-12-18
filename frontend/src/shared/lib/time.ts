/** All times are shown in Taipei time (decision X14); storage and the API stay in UTC. */
export const DISPLAY_TIME_ZONE = 'Asia/Taipei'
export const DISPLAY_TIME_ZONE_LABEL = '台北時間（UTC+8）'

const parts = (options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat('en-CA', { timeZone: DISPLAY_TIME_ZONE, hourCycle: 'h23', ...options })

const dateParts = parts({ year: 'numeric', month: '2-digit', day: '2-digit' })
const timeParts = parts({ hour: '2-digit', minute: '2-digit' })

/** 2026-11-18 */
export function formatDate(utcMs: number | string | Date): string {
  return dateParts.format(new Date(utcMs))
}

/** 2026-11-18 08:00 */
export function formatDateTime(utcMs: number | string | Date): string {
  const value = new Date(utcMs)
  return `${dateParts.format(value)} ${timeParts.format(value)}`
}
