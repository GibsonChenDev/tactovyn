import { create } from 'zustand'
import { readPref, savePref } from '@/shared/lib/prefs'

/**
 * The charts' background colour. A viewing preference like the candle colours: it applies to
 * every chart and never touches a backtest.
 */

/** Colours offered in the dialog, dark to light. Any other colour can be entered. */
export const CHART_BACKGROUNDS = [
  { color: '#000000', name: '純黑' },
  { color: '#131722', name: '深藍黑' },
  { color: '#1e222d', name: '石墨' },
  { color: '#0f1f33', name: '午夜藍' },
  { color: '#0f2622', name: '墨綠' },
  { color: '#2a2320', name: '深褐' },
  { color: '#ffffff', name: '純白' },
  { color: '#f0f3fa', name: '淺灰藍' },
  { color: '#e6e8ec', name: '淺灰' },
  { color: '#fdf6e3', name: '米黃' },
  { color: '#eaf4ee', name: '淺綠' },
  { color: '#fbeee6', name: '淺杏' },
] as const

/** `#rrggbb` in lower case, from what a person types (`#FFF`, `ffffff`); null when it is no colour. */
export function parseColor(input: string | null): string | null {
  const hex = (input ?? '').trim().replace(/^#/, '').toLowerCase()
  if (/^[0-9a-f]{6}$/.test(hex)) return `#${hex}`
  if (/^[0-9a-f]{3}$/.test(hex)) return `#${[...hex].map((c) => c + c).join('')}`
  return null
}

function channels(hex: string): number[] {
  return [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16))
}

/** `from` moved towards `to`: 0 gives `from`, 1 gives `to`. */
export function mix(from: string, to: string, share: number): string {
  const target = channels(to)
  return `#${channels(from)
    .map((c, i) => Math.round(c + (target[i]! - c) * share).toString(16).padStart(2, '0'))
    .join('')}`
}

function luminance(hex: string): number {
  const [r, g, b] = channels(hex).map((c) => {
    const v = c / 255
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4
  }) as [number, number, number]
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

/** WCAG contrast ratio of two colours, 1 to 21. */
export function contrast(a: string, b: string): number {
  const [x, y] = [luminance(a), luminance(b)]
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05)
}

/** The theme whose text reads best on a background (compared as white against near-black text). */
export function inkOn(background: string): 'dark' | 'light' {
  return contrast(background, '#e8ebf0') >= contrast(background, '#161b24') ? 'dark' : 'light'
}

const STORAGE_KEY = 'tactovyn.chartBackground'

interface ChartBackgroundState {
  /** `#rrggbb`, or null to follow the theme. */
  background: string | null
  setBackground: (background: string | null) => void
}

export const useChartBackground = create<ChartBackgroundState>((set) => ({
  background: parseColor(readPref(STORAGE_KEY)),
  setBackground: (background) => {
    savePref(STORAGE_KEY, background ?? '')
    set({ background })
  },
}))
