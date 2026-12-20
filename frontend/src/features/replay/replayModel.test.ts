import { describe, expect, it } from 'vitest'
import { paceText, progress, stepUnits } from './replayModel'

describe('replay model', () => {
  it('offers one minute, one hour and the strategy timeframes, smallest first, without duplicates', () => {
    expect(stepUnits('4H', '15m')).toEqual(['1m', '15m', '1H', '4H'])
    expect(stepUnits('1H', '30m')).toEqual(['1m', '30m', '1H'])
    expect(stepUnits('5m', '1m')).toEqual(['1m', '5m', '1H'])
    expect(stepUnits('1W', '1D')).toEqual(['1m', '1H', '1D', '1W'])
  })

  it('reports progress through the period, clamped', () => {
    expect(progress(100, 100, 200)).toBe(0)
    expect(progress(150, 100, 200)).toBe(0.5)
    expect(progress(200, 100, 200)).toBe(1)
    expect(progress(50, 100, 200)).toBe(0)
    expect(progress(999, 100, 200)).toBe(1)
    expect(progress(5, 10, 10)).toBe(1)
  })

  it('describes speed as market time per second', () => {
    expect(paceText(5, '1H')).toBe('每秒 5 根 1H K 線')
  })
})
