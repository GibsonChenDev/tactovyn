import { describe, expect, it } from 'vitest'
import type { BacktestSession } from '@/shared/api/client'
import { policyText, trim } from './policyText'

const config = (execution: Record<string, unknown>, riskPct = '3') =>
  ({ execution, account: { initial_balance: '10000', risk_pct: riskPct, leverage: 100 } }) as unknown as BacktestSession['config']

describe('policy text', () => {
  it('describes a fixed stop', () => {
    expect(policyText(config({ sl_mode: 'FIXED_PIPS', sl_pips: '30', sl_buffer_pips: '0', tp_rr: '2' }))).toBe(
      '固定停損 30 pips · 停利 2R · 每筆風險 3%',
    )
  })

  it('describes a structure stop with and without a buffer', () => {
    expect(policyText(config({ sl_mode: 'STRUCTURE', sl_pips: null, sl_buffer_pips: '0', tp_rr: '1.50' }, '1.5'))).toBe(
      '結構停損 · 停利 1.5R · 每筆風險 1.5%',
    )
    expect(policyText(config({ sl_mode: 'STRUCTURE', sl_pips: null, sl_buffer_pips: '2.0', tp_rr: '3' }))).toBe(
      '結構停損（外加 2 pips） · 停利 3R · 每筆風險 3%',
    )
  })

  it('drops only meaningless zeros', () => {
    expect([trim('30.0'), trim('1.50'), trim('100'), trim('0.5')]).toEqual(['30', '1.5', '100', '0.5'])
  })
})
