import { useDrawings, type ChartId } from './drawings'

/** A line of connected segments the user is still clicking out on one chart. */
export interface OpenPath {
  /** Points clicked so far. */
  placed: () => number
  undoPoint: () => void
  /** End the line here and get ready for the next one. */
  finish: () => void
}

/** Registered by each chart while the tool is armed, so shortcuts can reach the line. */
export const openPaths = new Map<ChartId, OpenPath>()

/** The line being drawn, if a first point has been placed. */
export function currentPath(): OpenPath | undefined {
  return [...openPaths.values()].find((path) => path.placed() > 0)
}

/** Take back the last click of the line being drawn, or else the last change to the drawings. */
export function undoDrawing(): void {
  const path = currentPath()
  if (path) path.undoPoint()
  else useDrawings.getState().undo()
}
