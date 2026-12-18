import { describe, expect, it } from 'vitest'
import type { DataDownload } from '@/shared/api/client'
import { addMonths, monthCount, monthOf, progressOf, rangeError } from './downloadView'

const TODAY = new Date(2026, 11, 19)
const job = (over: Partial<DataDownload>): DataDownload =>
  ({ state: 'RUNNING', phase: 'DOWNLOADING', month: '2026-10', month_index: 2, months: 3, bytes_done: 0, bytes_total: null, ...over }) as DataDownload

describe('months', () => {
  it('formats, shifts across years and counts inclusively', () => {
    expect(monthOf(TODAY)).toBe('2026-12')
    expect(addMonths('2026-01', -1)).toBe('2025-12')
    expect(addMonths('2026-12', 1)).toBe('2027-01')
    expect(monthCount('2025-11', '2026-02')).toBe(4)
  })
})

describe('rangeError', () => {
  it('accepts finished months within the limit', () => {
    expect(rangeError('2026-09', '2026-11', TODAY, 6)).toBeNull()
    expect(rangeError('2026-06', '2026-11', TODAY, 6)).toBeNull()
  })
  it('explains what is wrong', () => {
    expect(rangeError('', '2026-11', TODAY, 6)).toContain('請選擇')
    expect(rangeError('2026-11', '2026-10', TODAY, 6)).toContain('不能晚於')
    expect(rangeError('2026-11', '2026-12', TODAY, 6)).toContain('上個月')
    expect(rangeError('2026-05', '2026-11', TODAY, 6)).toContain('最多下載 6 個月')
  })
})

describe('progressOf', () => {
  it('measures across months and within the month being downloaded', () => {
    expect(progressOf(job({ bytes_done: 5 * 1024 * 1024, bytes_total: 10 * 1024 * 1024 }))).toEqual({
      text: '下載 2026-10（第 2／3 個月，5.0／10.0 MB）',
      fraction: 0.5,
    })
    expect(progressOf(job({ bytes_done: 3 * 1024 * 1024 })).text).toBe('下載 2026-10（第 2／3 個月，已下載 3.0 MB）')
    expect(progressOf(job({ bytes_done: 3 * 1024 * 1024 })).fraction).toBeCloseTo(1 / 3)
  })
  it('does not invent a percentage while importing or before the first report', () => {
    expect(progressOf(job({ month_index: 1, months: 1, bytes_done: 9, bytes_total: null })).fraction).toBeNull()
    expect(progressOf(job({ phase: 'IMPORTING' })).fraction).toBeNull()
    expect(progressOf(job({ phase: null, month_index: null, months: null })).fraction).toBeNull()
  })
})
