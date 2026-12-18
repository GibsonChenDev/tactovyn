import { create } from 'zustand'
import type { ChartId } from '@/features/chart/drawings'
import type { CandleScheme } from '@/features/chart/palette'

/** Viewing preferences shared by every session. Nothing here affects a backtest's result. */
interface WorkspaceState {
  london: boolean
  newyork: boolean
  syncCrosshair: boolean
  candleScheme: CandleScheme
  /** Chart shown alone; null shows both side by side. */
  maximized: ChartId | null
  toggle: (key: 'london' | 'newyork' | 'syncCrosshair') => void
  setMaximized: (chartId: ChartId | null) => void
  setCandleScheme: (scheme: CandleScheme) => void
}

const CANDLE_KEY = 'tactovyn.candles'

function savedCandleScheme(): CandleScheme {
  try {
    return localStorage.getItem(CANDLE_KEY) === 'mono' ? 'mono' : 'color'
  } catch {
    return 'color'
  }
}

export const useWorkspace = create<WorkspaceState>((set, get) => ({
  london: true,
  newyork: true,
  syncCrosshair: true,
  candleScheme: savedCandleScheme(),
  maximized: null,
  toggle: (key) => set({ [key]: !get()[key] } as Partial<WorkspaceState>),
  setMaximized: (maximized) => set({ maximized }),
  setCandleScheme: (candleScheme) => {
    try {
      localStorage.setItem(CANDLE_KEY, candleScheme)
    } catch {
      // Storage unavailable: the choice still applies for this visit.
    }
    set({ candleScheme })
  },
}))
