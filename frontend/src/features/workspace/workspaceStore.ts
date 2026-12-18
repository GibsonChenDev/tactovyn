import { create } from 'zustand'
import type { ChartId } from '@/features/chart/drawings'
import type { CandleScheme } from '@/features/chart/palette'

/** Viewing preferences shared by every session. Nothing here affects a backtest's result. */
interface WorkspaceState {
  london: boolean
  newyork: boolean
  syncCrosshair: boolean
  /** Draw the strategy's swings, levels and signals on the charts. */
  structure: boolean
  candleScheme: CandleScheme
  /** Chart shown alone; null shows both side by side. */
  maximized: ChartId | null
  /** The order ticket beside the charts. On narrow screens it opens over them. */
  ticketOpen: boolean
  /** The positions/orders/trades tables under the charts. */
  panelOpen: boolean
  toggle: (key: 'london' | 'newyork' | 'syncCrosshair' | 'structure' | 'ticketOpen' | 'panelOpen') => void
  setPanelOpen: (open: boolean) => void
  setMaximized: (chartId: ChartId | null) => void
  setCandleScheme: (scheme: CandleScheme) => void
}

/** From this width the order ticket sits beside the charts; below it, it opens over them. */
export const TICKET_DOCK_MIN_WIDTH = 900
export const TICKET_WIDTH = 300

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
  structure: true,
  candleScheme: savedCandleScheme(),
  maximized: null,
  ticketOpen: typeof window === 'undefined' || window.innerWidth >= 1024,
  panelOpen: typeof window === 'undefined' || window.innerHeight >= 800,
  setPanelOpen: (panelOpen) => set({ panelOpen }),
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
