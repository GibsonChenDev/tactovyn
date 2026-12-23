import { describe, expect, it } from 'vitest'
import { dashPattern, overlayStyles, styleControls } from './drawingStyle'
import { OVERLAY } from './overlays/names'

describe('styleControls', () => {
  it('offers colour and line to lines, colour and size to text, nothing to Fibonacci and positions', () => {
    expect(styleControls('segment')).toEqual({ color: true, line: true, text: false })
    expect(styleControls(OVERLAY.arrow)).toEqual({ color: true, line: true, text: false })
    expect(styleControls(OVERLAY.path)).toEqual({ color: true, line: true, text: false })
    expect(styleControls(OVERLAY.brush)).toEqual({ color: true, line: true, text: false })
    expect(styleControls(OVERLAY.text)).toEqual({ color: true, line: false, text: true })
    expect(styleControls(OVERLAY.fibRetracement)).toEqual({ color: false, line: false, text: false })
    expect(styleControls(OVERLAY.longPosition)).toEqual({ color: false, line: false, text: false })
  })
})

describe('overlayStyles', () => {
  it('spells out the theme defaults so an undone colour does not linger', () => {
    const styles = overlayStyles('segment', undefined, '#C9A227') as { line: Record<string, unknown> }
    expect(styles.line).toMatchObject({ color: '#C9A227', size: 1.5, style: 'solid' })
  })

  it('applies colour, width and dash to lines and box borders', () => {
    const styles = overlayStyles(OVERLAY.rect, { color: '#2962FF', width: 3, dash: 'dotted' }, '#C9A227') as {
      line: Record<string, unknown>
      rect: Record<string, unknown>
    }
    expect(styles.line).toMatchObject({ color: '#2962FF', size: 3, style: 'dashed', dashedValue: dashPattern('dotted', 3) })
    expect(styles.rect).toMatchObject({ borderColor: '#2962FF', borderSize: 3, borderStyle: 'dashed', color: 'rgba(41, 98, 255, 0.12)' })
  })

  it('leaves Fibonacci alone', () => {
    expect(overlayStyles(OVERLAY.fibRetracement, { color: '#2962FF' }, '#C9A227')).toBeUndefined()
  })
})
