import { create } from 'zustand'
import type { DrawingStyle } from './drawings'

/** Off, snap only near a bar's open/high/low/close, or always snap to the nearest of them. */
export type MagnetMode = 'off' | 'weak' | 'strong'

/**
 * How the drawing tools behave. Preferences kept on this computer, like the Fibonacci settings:
 * they never touch a backtest.
 */
export interface DrawingPrefs {
  magnet: MagnetMode
  /** Keep the tool armed after a drawing is finished, to draw several in a row. */
  stayInDrawMode: boolean
  /** No drawing can be dragged while this is on; each can still be selected. */
  lockAll: boolean
  /** The style last chosen for each kind of drawing, given to the next one drawn. */
  lastStyle: Record<string, DrawingStyle>
  /** For each group of tools in the rail, the tool it shows: the one picked last. */
  groupTool: Record<string, string>
}

interface DrawingPrefsState extends DrawingPrefs {
  setMagnet: (magnet: MagnetMode) => void
  toggleStayInDrawMode: () => void
  toggleLockAll: () => void
  rememberStyle: (overlay: string, style: DrawingStyle) => void
  setGroupTool: (group: string, tool: string) => void
}

const STORAGE_KEY = 'tactovyn.drawingPrefs'

const DEFAULT_PREFS: DrawingPrefs = { magnet: 'off', stayInDrawMode: false, lockAll: false, lastStyle: {}, groupTool: {} }

const MAGNETS: readonly MagnetMode[] = ['off', 'weak', 'strong']

function loadPrefs(): DrawingPrefs {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return DEFAULT_PREFS
    const parsed = JSON.parse(raw) as Partial<DrawingPrefs>
    return {
      magnet: MAGNETS.includes(parsed.magnet as MagnetMode) ? (parsed.magnet as MagnetMode) : 'off',
      stayInDrawMode: parsed.stayInDrawMode === true,
      lockAll: parsed.lockAll === true,
      lastStyle: parsed.lastStyle && typeof parsed.lastStyle === 'object' ? parsed.lastStyle : {},
      groupTool: parsed.groupTool && typeof parsed.groupTool === 'object' ? parsed.groupTool : {},
    }
  } catch {
    return DEFAULT_PREFS
  }
}

export const useDrawingPrefs = create<DrawingPrefsState>((set, get) => {
  const apply = (patch: Partial<DrawingPrefs>) => {
    const { magnet, stayInDrawMode, lockAll, lastStyle, groupTool } = get()
    const next: DrawingPrefs = { magnet, stayInDrawMode, lockAll, lastStyle, groupTool, ...patch }
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(next))
    } catch {
      // Storage unavailable: the choice still applies for this visit.
    }
    set(next)
  }
  return {
    ...loadPrefs(),
    setMagnet: (magnet) => apply({ magnet }),
    toggleStayInDrawMode: () => apply({ stayInDrawMode: !get().stayInDrawMode }),
    toggleLockAll: () => apply({ lockAll: !get().lockAll }),
    rememberStyle: (overlay, style) =>
      apply({ lastStyle: { ...get().lastStyle, [overlay]: { ...get().lastStyle[overlay], ...style } } }),
    setGroupTool: (group, tool) => {
      if (get().groupTool[group] !== tool) apply({ groupTool: { ...get().groupTool, [group]: tool } })
    },
  }
})

/** The chart library's name for a magnet mode. */
export function overlayMode(magnet: MagnetMode): 'normal' | 'weak_magnet' | 'strong_magnet' {
  return magnet === 'weak' ? 'weak_magnet' : magnet === 'strong' ? 'strong_magnet' : 'normal'
}
