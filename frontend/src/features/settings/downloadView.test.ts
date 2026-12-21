import { describe, expect, it } from 'vitest'
import type { DataActivity } from '@/shared/api/client'
import { activityOf, addMonths, availableMonths, isBusy, monthCount, monthOf, rangeError } from './downloadView'

const TODAY = new Date(2026, 11, 19)
const activity = (over: Partial<DataActivity>): DataActivity => ({
  symbol: 'XAUUSD',
  month: '2026-10',
  phase: 'DOWNLOADING',
  bytes_done: 0,
  bytes_total: null,
  ...over,
})

describe('months', () => {
  it('formats, shifts across years and counts inclusively', () => {
    expect(monthOf(TODAY)).toBe('2026-12')
    expect(addMonths('2026-01', -1)).toBe('2025-12')
    expect(addMonths('2026-12', 1)).toBe('2027-01')
    expect(monthCount('2025-11', '2026-02')).toBe(4)
  })
})

describe('rangeError', () => {
  const EUR = [{ first: '2015-09', last: '2026-11' }]
  const SOL = [
    { first: '2021-10', last: '2024-07' },
    { first: '2025-10', last: '2026-11' },
  ]
  it('accepts any number of finished months', () => {
    expect(rangeError('2026-09', '2026-11', TODAY, 'EURUSD', EUR)).toBeNull()
    expect(rangeError('2020-01', '2026-11', TODAY, 'EURUSD', EUR)).toBeNull()
  })
  it('explains what is wrong', () => {
    expect(rangeError('', '2026-11', TODAY, 'EURUSD', EUR)).toContain('請選擇')
    expect(rangeError('2026-11', '2026-10', TODAY, 'EURUSD', EUR)).toContain('不能晚於')
    expect(rangeError('2026-11', '2026-12', TODAY, 'EURUSD', EUR)).toContain('上個月')
    expect(rangeError('2014-12', '2015-02', TODAY, 'EURUSD', EUR)).toContain('2015-09 至 2026-11')
    expect(rangeError('2026-09', '2026-11', TODAY, 'GBPUSD', [])).toContain('沒有可以下載')
  })
  it('skips months inside the range that Exness never published', () => {
    expect(rangeError('2024-06', '2025-11', TODAY, 'SOLUSD', SOL)).toBeNull()
    expect(availableMonths('2024-06', '2025-11', SOL)).toBe(4)
    expect(rangeError('2024-09', '2025-08', TODAY, 'SOLUSD', SOL)).toContain('2021-10 至 2024-07、2025-10 至 2026-11')
    expect(availableMonths('2015-01', '2015-10', EUR)).toBe(2)
  })
})

describe('activityOf', () => {
  it('measures the month in flight when its size is known', () => {
    expect(activityOf(activity({ bytes_done: 5 * 1024 * 1024, bytes_total: 10 * 1024 * 1024 }))).toEqual({
      text: 'XAUUSD 2026-10：下載中（5.0／10.0 MB）',
      fraction: 0.5,
    })
    expect(activityOf(activity({ bytes_done: 3 * 1024 * 1024 }))).toEqual({
      text: 'XAUUSD 2026-10：下載中（已下載 3.0 MB）',
      fraction: null,
    })
  })
  it('does not invent a percentage while importing', () => {
    expect(activityOf(activity({ phase: 'IMPORTING' })).fraction).toBeNull()
  })
})

describe('isBusy', () => {
  const idle = { available: true, downloading: null, importing: null, queued: [], failed: [], finished: [], added: [] }
  it('is busy while months are queued or in progress', () => {
    expect(isBusy(idle)).toBe(false)
    expect(isBusy({ ...idle, queued: [{ symbol: 'EURUSD', month: '2026-10' }] })).toBe(true)
    expect(isBusy(undefined)).toBe(false)
  })
})
