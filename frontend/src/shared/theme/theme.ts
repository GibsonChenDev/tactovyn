import { create } from 'zustand'
import { savePref } from '@/shared/lib/prefs'

export type Theme = 'dark' | 'light'
const STORAGE_KEY = 'tactovyn.theme'

const CANVAS_TOKENS = [
  '--bg', '--surface', '--elevated', '--border', '--text', '--text-muted', '--text-faint',
  '--accent', '--profit', '--loss', '--warning', '--london', '--newyork',
] as const

function initialTheme(): Theme {
  return document.documentElement.dataset.theme === 'light' ? 'light' : 'dark'
}

interface ThemeState {
  theme: Theme
  toggle: () => void
}

export const useTheme = create<ThemeState>((set, get) => ({
  theme: initialTheme(),
  toggle: () => {
    const theme: Theme = get().theme === 'dark' ? 'light' : 'dark'
    document.documentElement.dataset.theme = theme
    savePref(STORAGE_KEY, theme)
    set({ theme })
  },
}))

/** Reads a theme's design tokens as concrete colours, for canvas rendering. */
export function tokensOf(theme: Theme): (name: (typeof CANVAS_TOKENS)[number]) => string {
  // The tokens are defined for any element carrying `data-theme`, not only the page itself.
  const probe = document.createElement('div')
  probe.dataset.theme = theme
  document.body.append(probe)
  const style = getComputedStyle(probe)
  const values = new Map(CANVAS_TOKENS.map((name) => [name, style.getPropertyValue(name).trim()]))
  probe.remove()
  return (name) => values.get(name) ?? ''
}

/** `#rrggbb` → `rgba(r,g,b,a)`; canvas layers need alpha variants of tokens. */
export function withAlpha(hex: string, alpha: number): string {
  const value = hex.replace('#', '')
  const r = parseInt(value.slice(0, 2), 16)
  const g = parseInt(value.slice(2, 4), 16)
  const b = parseInt(value.slice(4, 6), 16)
  return `rgba(${r}, ${g}, ${b}, ${alpha})`
}
