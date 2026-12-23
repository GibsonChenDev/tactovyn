import { describe, expect, it } from 'vitest'
import { CHART_BACKGROUNDS, contrast, inkOn, mix, parseColor } from './chartBackground'

const INK = { dark: '#e8ebf0', light: '#161b24' } as const

describe('parseColor', () => {
  it('accepts what people type and rejects the rest', () => {
    expect(parseColor('#1E222D')).toBe('#1e222d')
    expect(parseColor(' ffffff ')).toBe('#ffffff')
    expect(parseColor('#fa0')).toBe('#ffaa00')
    for (const bad of [null, '', '#12345', '#gggggg', 'red', '#1234567']) expect(parseColor(bad)).toBeNull()
  })
})

describe('text on a chosen background', () => {
  it('is light on dark colours and dark on light ones', () => {
    expect(inkOn('#000000')).toBe('dark')
    expect(inkOn('#ffffff')).toBe('light')
    expect(inkOn('#ffeb3b')).toBe('light')
    expect(inkOn('#2962ff')).toBe('dark')
  })

  it('stays readable on every offered colour, axis labels included', () => {
    for (const { color } of CHART_BACKGROUNDS) {
      const text = INK[inkOn(color)]
      expect(contrast(color, text), color).toBeGreaterThan(7)
      expect(contrast(color, mix(color, text, 0.7)), color).toBeGreaterThan(4.5)
    }
  })

  it('stays readable on any colour at all', () => {
    for (let v = 0; v < 256; v += 5) {
      const grey = mix('#000000', '#ffffff', v / 255)
      expect(contrast(grey, INK[inkOn(grey)]), grey).toBeGreaterThan(3.5)
    }
  })
})

it('mixes two colours', () => {
  expect(mix('#000000', '#ffffff', 0)).toBe('#000000')
  expect(mix('#000000', '#ffffff', 1)).toBe('#ffffff')
  expect(mix('#000000', '#ff8000', 0.5)).toBe('#804000')
})
