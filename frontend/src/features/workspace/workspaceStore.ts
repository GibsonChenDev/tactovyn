import { create } from 'zustand'
import type { ChartId } from '@/features/chart/drawings'
import type { CandleScheme } from '@/features/chart/palette'
import { readPref, savePref } from '@/shared/lib/prefs'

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
  /** Height of the tables' area, dragged by the user; kept on this computer. */
  panelHeight: number
  setPanelHeight: (height: number) => void
  toggle: (key: 'london' | 'newyork' | 'syncCrosshair' | 'structure' | 'ticketOpen' | 'panelOpen') => void
  setPanelOpen: (open: boolean) => void
  setMaximized: (chartId: ChartId | null) => void
  setCandleScheme: (scheme: CandleScheme) => void
}

/** From this width the order ticket sits beside the charts; below it, it opens over them. */
export const TICKET_DOCK_MIN_WIDTH = 900
export const TICKET_WIDTH = 300

const CANDLE_KEY = 'tactovyn.candles'
const SHOWN_KEY = 'tactovyn.workspace'
const PANEL_HEIGHT_KEY = 'tactovyn.panelHeight'

export const PANEL_HEIGHT_DEFAULT = 168
/** About three table rows under the header. */
export const PANEL_HEIGHT_MIN = 96

function savedPanelHeight(): number {
  const value = Number(readPref(PANEL_HEIGHT_KEY))
  return Number.isFinite(value) && value >= PANEL_HEIGHT_MIN ? Math.round(value) : PANEL_HEIGHT_DEFAULT
}

/** What is switched on in the workspace. Only what the user has switched is kept. */
type Shown = Pick<WorkspaceState, 'london' | 'newyork' | 'syncCrosshair' | 'structure' | 'ticketOpen' | 'panelOpen'>

function savedShown(): Partial<Shown> {
  try {
    const parsed = JSON.parse(readPref(SHOWN_KEY) ?? '{}') as Record<string, unknown> | null
    return Object.fromEntries(
      (['london', 'newyork', 'syncCrosshair', 'structure', 'ticketOpen', 'panelOpen'] as const)
        .filter((key) => typeof parsed?.[key] === 'boolean')
        .map((key) => [key, parsed?.[key]]),
    )
  } catch {
    return {}
  }
}

function saveShown(patch: Partial<Shown>): void {
  savePref(SHOWN_KEY, JSON.stringify({ ...savedShown(), ...patch }))
}

export const useWorkspace = create<WorkspaceState>((set, get) => ({
  london: true,
  newyork: true,
  syncCrosshair: true,
  structure: true,
  candleScheme: readPref(CANDLE_KEY) === 'mono' ? 'mono' : 'color',
  maximized: null,
  ticketOpen: typeof window === 'undefined' || window.innerWidth >= 1024,
  panelOpen: typeof window === 'undefined' || window.innerHeight >= 800,
  ...savedShown(),
  setPanelOpen: (panelOpen) => {
    saveShown({ panelOpen })
    set({ panelOpen })
  },
  panelHeight: savedPanelHeight(),
  setPanelHeight: (height) => {
    const panelHeight = Math.max(PANEL_HEIGHT_MIN, Math.round(height))
    savePref(PANEL_HEIGHT_KEY, String(panelHeight))
    set({ panelHeight })
  },
  toggle: (key) => {
    const change = { [key]: !get()[key] } as Partial<Shown>
    saveShown(change)
    set(change)
  },
  setMaximized: (maximized) => set({ maximized }),
  setCandleScheme: (candleScheme) => {
    savePref(CANDLE_KEY, candleScheme)
    set({ candleScheme })
  },
}))
