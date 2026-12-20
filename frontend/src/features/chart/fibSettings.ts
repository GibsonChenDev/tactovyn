import { create } from 'zustand'
import { FIB_RETRACEMENT_LEVELS, normalizeFibLevels } from './drawingMath'

/**
 * How Fibonacci drawings look. A viewing preference kept on this computer: it applies to every
 * Fibonacci drawing on every chart and never touches a backtest.
 */
export interface FibStyle {
  /** Retracement ratios drawn, ascending. */
  levels: number[]
  /** Run the level lines to the chart's right edge instead of stopping at the swing's end. */
  extendRight: boolean
}

interface FibSettingsState extends FibStyle {
  /** The settings dialog over the chart, opened by double-clicking a retracement. */
  dialogOpen: boolean
  setLevels: (levels: number[]) => void
  toggleLevel: (level: number) => void
  setExtendRight: (extendRight: boolean) => void
  reset: () => void
  setDialogOpen: (open: boolean) => void
}

const STORAGE_KEY = 'tactovyn.fib'

export const DEFAULT_FIB_STYLE: FibStyle = { levels: [...FIB_RETRACEMENT_LEVELS], extendRight: false }

function loadStyle(): FibStyle {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return DEFAULT_FIB_STYLE
    const parsed = JSON.parse(raw) as Partial<FibStyle>
    return {
      levels: normalizeFibLevels(Array.isArray(parsed.levels) ? parsed.levels : []),
      extendRight: parsed.extendRight === true,
    }
  } catch {
    return DEFAULT_FIB_STYLE
  }
}

function saveStyle(style: FibStyle): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(style))
  } catch {
    // Storage unavailable: the choice still applies for this visit.
  }
}

export const useFibSettings = create<FibSettingsState>((set, get) => {
  const apply = (patch: Partial<FibStyle>) => {
    const next: FibStyle = { levels: get().levels, extendRight: get().extendRight, ...patch }
    saveStyle(next)
    set(next)
  }
  return {
    ...loadStyle(),
    dialogOpen: false,
    setLevels: (levels) => apply({ levels: normalizeFibLevels(levels) }),
    toggleLevel: (level) => {
      const { levels } = get()
      if (levels.includes(level)) {
        // At least one level stays on; an empty retracement would look like a lost drawing.
        if (levels.length > 1) apply({ levels: levels.filter((l) => l !== level) })
      } else apply({ levels: normalizeFibLevels([...levels, level]) })
    },
    setExtendRight: (extendRight) => apply({ extendRight }),
    reset: () => apply({ ...DEFAULT_FIB_STYLE, levels: [...DEFAULT_FIB_STYLE.levels] }),
    setDialogOpen: (dialogOpen) => set({ dialogOpen }),
  }
})
