import { describe, expect, it } from 'vitest'
import type { CloudReport, CloudUpload } from '@/shared/api/client'
import { hostOf, matchesReport, newPasswordError, NO_REPORT_FILTERS, uploadStatusText } from './cloudView'

const report = (owner: string, name: string, symbol: string, mode: 'MANUAL' | 'AUTO') =>
  ({ id: name, owner, summary: { name, symbol, mode } }) as CloudReport

describe('matchesReport', () => {
  const gold = report('ivy', 'Gold breakout', 'XAUUSD', 'AUTO')
  it('shows everything without filters', () => {
    expect(matchesReport(gold, NO_REPORT_FILTERS)).toBe(true)
  })
  it('matches the name without regard to case or surrounding spaces', () => {
    expect(matchesReport(gold, { ...NO_REPORT_FILTERS, text: '  GOLD ' })).toBe(true)
    expect(matchesReport(gold, { ...NO_REPORT_FILTERS, text: 'euro' })).toBe(false)
  })
  it('requires every chosen filter to match', () => {
    expect(matchesReport(gold, { text: '', symbol: 'XAUUSD', mode: 'AUTO', owner: 'ivy' })).toBe(true)
    expect(matchesReport(gold, { text: '', symbol: 'XAUUSD', mode: 'MANUAL', owner: 'ivy' })).toBe(false)
    expect(matchesReport(gold, { text: '', symbol: 'EURUSD', mode: '', owner: '' })).toBe(false)
    expect(matchesReport(gold, { text: '', symbol: '', mode: '', owner: 'otto' })).toBe(false)
  })
})

describe('newPasswordError', () => {
  it('asks for at least ten characters before comparing', () => {
    expect(newPasswordError('short', 'short')).toBe('新密碼至少需要 10 個字元。')
  })
  it('asks for the same password twice', () => {
    expect(newPasswordError('long-enough-1', 'long-enough-2')).toBe('兩次輸入的新密碼不一致。')
    expect(newPasswordError('long-enough-1', 'long-enough-1')).toBeNull()
  })
})

describe('uploadStatusText', () => {
  // 2025-03-07 02:30 UTC is 10:30 in Taipei.
  const at = Date.UTC(2025, 2, 7, 2, 30)
  const upload = (current: boolean) => ({ uploaded_at_utc_ms: at, current }) as CloudUpload
  it('says nothing before the first upload', () => {
    expect(uploadStatusText(undefined)).toBeNull()
  })
  it('gives the upload time in Taipei time', () => {
    expect(uploadStatusText(upload(true))).toBe('已上傳到後台 · 2025-03-07 10:30')
  })
  it('says when the backtest changed after the upload', () => {
    expect(uploadStatusText(upload(false))).toBe('後台是 2025-03-07 10:30 的版本，之後回測有變動，可重新上傳')
  })
})

describe('hostOf', () => {
  it('shows the host of an address and leaves anything else as typed', () => {
    expect(hostOf('https://reports.example.com/')).toBe('reports.example.com')
    expect(hostOf('http://127.0.0.1:8020')).toBe('127.0.0.1:8020')
    expect(hostOf('not an address')).toBe('not an address')
  })
})
