import { describe, expect, it } from 'vitest'
import type { SessionData } from '@/shared/api/client'
import { dataBadge, dataProgress } from './dataView'

const data = (over: Partial<SessionData>): SessionData => ({
  state: 'PENDING',
  months: 4,
  months_ready: 1,
  month: '2026-10',
  phase: 'DOWNLOADING',
  bytes_done: 30 * 1024 * 1024,
  bytes_total: 60 * 1024 * 1024,
  error: null,
  ...over,
})

describe('session data', () => {
  it('says what is downloading and measures it by month', () => {
    expect(dataProgress(data({}))).toEqual({
      text: '已備齊 1／4 個月，正在下載 2026-10（30.0／60.0 MB）…',
      fraction: (1 + 0.25) / 4,
    })
    expect(dataProgress(data({ phase: 'IMPORTING' })).text).toContain('正在檢查並轉換 2026-10')
    expect(dataProgress(data({ phase: null })).text).toBe('已備齊 1／4 個月，2026-10 排隊中…')
  })
  it('shows the reason a month failed', () => {
    expect(dataProgress(data({ state: 'FAILED', error: 'Exness 沒有 EURUSD 2026-10 的資料檔。' })).text).toContain('Exness 沒有')
    expect(dataBadge(data({ state: 'FAILED' }))).toBe('資料下載失敗')
  })
  it('has no badge once everything is here', () => {
    expect(dataBadge(data({ state: 'READY' }))).toBeNull()
    expect(dataBadge(data({}))).toBe('下載資料 1/4')
  })
})
