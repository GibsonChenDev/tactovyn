import { describe, expect, it } from 'vitest'
import type { DataActivity } from '@/shared/api/client'
import { activityOf, addMonths, isBusy, monthCount, monthOf, rangeError } from './downloadView'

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
  it('accepts any number of finished months', () => {
    expect(rangeError('2026-09', '2026-11', TODAY)).toBeNull()
    expect(rangeError('2020-01', '2026-11', TODAY)).toBeNull()
  })
  it('explains what is wrong', () => {
    expect(rangeError('', '2026-11', TODAY)).toContain('請選擇')
    expect(rangeError('2026-11', '2026-10', TODAY)).toContain('不能晚於')
    expect(rangeError('2026-11', '2026-12', TODAY)).toContain('上個月')
    expect(rangeError('2014-12', '2015-02', TODAY)).toContain('2015-01')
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
