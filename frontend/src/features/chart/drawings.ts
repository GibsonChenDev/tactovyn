import { create } from 'zustand'
import { OVERLAY } from './overlays/names'

export type ChartId = 'anchor' | 'confirm'

export type ToolId =
  | 'cursor'
  | 'trend'
  | 'ray'
  | 'hray'
  | 'hline'
  | 'vline'
  | 'channel'
  | 'path'
  | 'brush'
  | 'rect'
  | 'fibRetracement'
  | 'fibExtension'
  | 'measure'
  | 'arrow'
  | 'text'
  | 'longPosition'
  | 'shortPosition'

/** Chart overlay drawn by each tool. */
export const TOOL_OVERLAY: Record<Exclude<ToolId, 'cursor'>, string> = {
  trend: 'segment',
  ray: 'rayLine',
  hray: 'horizontalRayLine',
  hline: OVERLAY.horizontalLine,
  vline: 'verticalStraightLine',
  channel: 'parallelStraightLine',
  path: OVERLAY.path,
  brush: OVERLAY.brush,
  rect: OVERLAY.rect,
  fibRetracement: OVERLAY.fibRetracement,
  fibExtension: OVERLAY.fibExtension,
  measure: OVERLAY.measure,
  arrow: OVERLAY.arrow,
  text: OVERLAY.text,
  longPosition: OVERLAY.longPosition,
  shortPosition: OVERLAY.shortPosition,
}

/** Tools that draw one after another until the user leaves them; the rest go back to the cursor. */
export const REPEATING_TOOLS: ReadonlySet<ToolId> = new Set<ToolId>(['path', 'brush'])

/** Most points one drawing may have; the server refuses more. */
export const MAX_DRAWING_POINTS = 1000

export type LineDash = 'solid' | 'dashed' | 'dotted'

/** A drawing's own look. Anything left out uses the theme's drawing colour and a thin solid line. */
export interface DrawingStyle {
  color?: string
  width?: number
  dash?: LineDash
  /** Text drawings only, in pixels. */
  fontSize?: number
}

export interface DrawingPoint {
  timestamp: number
  value: number
}

/** A user drawing, stored in time/price coordinates so it never drifts on resize or reload. */
export interface Drawing {
  id: string
  symbol: string
  chartId: ChartId
  overlay: string
  points: DrawingPoint[]
  style?: DrawingStyle
  /** What a text drawing says. */
  text?: string
  /** A locked drawing can still be selected, but not dragged. */
  locked?: boolean
}

/** The parts of a drawing that the toolbar over a selected drawing can change. */
export type DrawingPatch = Partial<Pick<Drawing, 'style' | 'text' | 'locked'>>

const HISTORY_LIMIT = 100

interface DrawingState {
  drawings: Drawing[]
  past: Drawing[][]
  future: Drawing[][]
  activeTool: ToolId
  selectedId: string | null
  hidden: boolean
  /** Replace everything with drawings read from storage; this is not an undoable edit. */
  load: (drawings: Drawing[]) => void
  setTool: (tool: ToolId) => void
  select: (id: string | null) => void
  add: (drawing: Drawing) => void
  updatePoints: (id: string, points: DrawingPoint[]) => void
  /** Change a drawing's style, text or lock; one undo step. */
  update: (id: string, patch: DrawingPatch) => void
  remove: (id: string) => void
  clear: () => void
  undo: () => void
  redo: () => void
  toggleHidden: () => void
}

export const useDrawings = create<DrawingState>((set, get) => {
  const commit = (next: Drawing[]) => {
    const { drawings, past } = get()
    set({ drawings: next, past: [...past, drawings].slice(-HISTORY_LIMIT), future: [] })
  }
  return {
    drawings: [],
    past: [],
    future: [],
    activeTool: 'cursor',
    selectedId: null,
    hidden: false,
    load: (drawings) =>
      set({ drawings, past: [], future: [], selectedId: null, activeTool: 'cursor', hidden: false }),
    setTool: (activeTool) => set({ activeTool }),
    select: (selectedId) => set({ selectedId }),
    add: (drawing) => commit([...get().drawings, drawing]),
    updatePoints: (id, points) => {
      const current = get().drawings.find((d) => d.id === id)
      if (!current || JSON.stringify(current.points) === JSON.stringify(points)) return
      commit(get().drawings.map((d) => (d.id === id ? { ...d, points } : d)))
    },
    update: (id, patch) => {
      const current = get().drawings.find((d) => d.id === id)
      if (!current) return
      const next: Drawing = { ...current, ...patch }
      if (patch.style) next.style = { ...current.style, ...patch.style }
      if (JSON.stringify(next) === JSON.stringify(current)) return
      commit(get().drawings.map((d) => (d.id === id ? next : d)))
    },
    remove: (id) => {
      if (!get().drawings.some((d) => d.id === id)) return
      commit(get().drawings.filter((d) => d.id !== id))
      if (get().selectedId === id) set({ selectedId: null })
    },
    clear: () => {
      if (get().drawings.length === 0) return
      commit([])
      set({ selectedId: null })
    },
    undo: () => {
      const { past, drawings, future } = get()
      const previous = past.at(-1)
      if (!previous) return
      set({ drawings: previous, past: past.slice(0, -1), future: [drawings, ...future], selectedId: null })
    },
    redo: () => {
      const { past, drawings, future } = get()
      const next = future[0]
      if (!next) return
      set({ drawings: next, past: [...past, drawings], future: future.slice(1), selectedId: null })
    },
    toggleHidden: () => set({ hidden: !get().hidden }),
  }
})
