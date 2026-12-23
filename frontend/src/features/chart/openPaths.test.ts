import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useDrawings } from './drawings'
import { currentPath, openPaths, undoDrawing, type OpenPath } from './openPaths'

const path = (points: number): OpenPath => ({ placed: () => points, undoPoint: vi.fn(), finish: vi.fn() })

beforeEach(() => {
  openPaths.clear()
  useDrawings.setState({ drawings: [], past: [], future: [] })
})

describe('the line being drawn', () => {
  it('is the one with a first point, whichever chart it is on', () => {
    const confirm = path(1)
    openPaths.set('anchor', path(0))
    expect(currentPath()).toBeUndefined()
    openPaths.set('confirm', confirm)
    expect(currentPath()).toBe(confirm)
  })

  it('takes undo for itself; without one, undo changes the drawings', () => {
    useDrawings.getState().add({ id: 'a', symbol: 'EURUSD', chartId: 'anchor', overlay: 'segment', points: [{ timestamp: 1, value: 1 }] })
    const open = path(2)
    openPaths.set('anchor', open)
    undoDrawing()
    expect(open.undoPoint).toHaveBeenCalledOnce()
    expect(useDrawings.getState().drawings).toHaveLength(1)
    openPaths.clear()
    undoDrawing()
    expect(useDrawings.getState().drawings).toHaveLength(0)
  })
})
