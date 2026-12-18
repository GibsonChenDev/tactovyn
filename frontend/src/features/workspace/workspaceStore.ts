import { create } from 'zustand'
import type { ChartId } from '@/features/chart/drawings'
import type { CandleScheme } from '@/features/chart/palette'
import type { Timeframe } from '@/features/chart/timeframes'

interface WorkspaceState {
  symbol: string
  timeframes: Record<ChartId, Timeframe>
  london: boolean
  newyork: boolean
  syncCrosshair: boolean
  dayMarkers: boolean
  candleScheme: CandleScheme
  /** Chart shown alone; null shows both side by side. */
  maximized: ChartId | null
  setSymbol: (symbol: string) => void
  setTimeframe: (chartId: ChartId, timeframe: Timeframe) => void
  toggle: (key: 'london' | 'newyork' | 'syncCrosshair' | 'dayMarkers') => void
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
  symbol: 'EURUSD',
  timeframes: { anchor: '1H', confirm: '30m' },
  london: true,
  newyork: true,
  syncCrosshair: true,
  dayMarkers: false,
  candleScheme: savedCandleScheme(),
  maximized: null,
  setSymbol: (symbol) => set({ symbol }),
  setTimeframe: (chartId, timeframe) =>
    set({ timeframes: { ...get().timeframes, [chartId]: timeframe } }),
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
