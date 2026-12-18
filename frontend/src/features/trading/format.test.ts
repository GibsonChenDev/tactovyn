import { describe, expect, it } from 'vitest'
import { formatMoney, formatSigned, formatSignedMoney, isPrice, pnlClass, toPriceText } from './format'

describe('money', () => {
  it('groups thousands and keeps two decimals', () => {
    expect(formatMoney('10000')).toBe('10,000.00')
    expect(formatMoney('2400.125')).toBe('2,400.13')
    expect(formatMoney(null)).toBe('—')
  })

  it('signs profits and losses but not zero', () => {
    expect(formatSignedMoney('29.8')).toBe('+29.80')
    expect(formatSignedMoney('-30.2')).toBe('−30.20')
    expect(formatSignedMoney('0.000')).toBe('0.00')
    expect(formatSignedMoney('-0.001')).toBe('0.00')
    expect(formatSignedMoney(null)).toBe('—')
  })

  it('signs plain values with a suffix', () => {
    expect(formatSigned('12.5', ' pips')).toBe('+12.5 pips')
    expect(formatSigned('-1.00', 'R')).toBe('−1.00R')
    expect(formatSigned('0.0')).toBe('0.0')
    expect(formatSigned(null)).toBe('—')
  })

  it('colours by sign', () => {
    expect(pnlClass('3')).toBe('text-profit')
    expect(pnlClass('-3')).toBe('text-loss')
    expect(pnlClass('0.00')).toBe('text-text')
    expect(pnlClass(null)).toBe('text-text')
  })
})

describe('prices', () => {
  it('accepts only positive numbers on the price grid', () => {
    expect(isPrice('1.10000', 5)).toBe(true)
    expect(isPrice('4000', 3)).toBe(true)
    expect(isPrice('1.100001', 5)).toBe(false)
    expect(isPrice('0', 5)).toBe(false)
    expect(isPrice('', 5)).toBe(false)
    expect(isPrice('1e5', 5)).toBe(false)
    expect(isPrice('-1.1', 5)).toBe(false)
  })

  it('rounds chart coordinates to the grid', () => {
    expect(toPriceText(1.0999949, 5)).toBe('1.09999')
    expect(toPriceText(3995.12345, 3)).toBe('3995.123')
  })
})
