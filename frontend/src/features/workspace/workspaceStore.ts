import { create } from 'zustand'
import type { ChartId } from '@/features/chart/drawings'
import type { Timeframe } from '@/features/chart/timeframes'

interface WorkspaceState {
  symbol: string
  timeframes: Record<ChartId, Timeframe>
  london: boolean
  newyork: boolean
  syncCrosshair: boolean
  dayMarkers: boolean
  /** Chart shown alone; null shows both side by side. */
  maximized: ChartId | null
  setSymbol: (symbol: string) => void
  setTimeframe: (chartId: ChartId, timeframe: Timeframe) => void
  toggle: (key: 'london' | 'newyork' | 'syncCrosshair' | 'dayMarkers') => void
  setMaximized: (chartId: ChartId | null) => void
}

export const useWorkspace = create<WorkspaceState>((set, get) => ({
  symbol: 'EURUSD',
  timeframes: { anchor: '1H', confirm: '30m' },
  london: true,
  newyork: true,
  syncCrosshair: true,
  dayMarkers: false,
  maximized: null,
  setSymbol: (symbol) => set({ symbol }),
  setTimeframe: (chartId, timeframe) =>
    set({ timeframes: { ...get().timeframes, [chartId]: timeframe } }),
  toggle: (key) => set({ [key]: !get()[key] } as Partial<WorkspaceState>),
  setMaximized: (maximized) => set({ maximized }),
}))
