import { beforeEach, describe, expect, it } from 'vitest'
import { useDrawings, type Drawing } from './drawings'

const drawing = (id: string, value = 1): Drawing => ({
  id,
  symbol: 'EURUSD',
  chartId: 'anchor',
  overlay: 'segment',
  points: [{ timestamp: 1000, value }],
})

const ids = () => useDrawings.getState().drawings.map((d) => d.id)

beforeEach(() => {
  useDrawings.setState({ drawings: [], past: [], future: [], selectedId: null, hidden: false })
})

describe('drawing history', () => {
  it('undoes and redoes add, move and remove in order', () => {
    const store = useDrawings.getState()
    store.add(drawing('a'))
    store.add(drawing('b'))
    store.updatePoints('a', [{ timestamp: 2000, value: 5 }])
    store.remove('b')
    expect(ids()).toEqual(['a'])

    store.undo()
    expect(ids()).toEqual(['a', 'b'])
    store.undo()
    expect(useDrawings.getState().drawings[0]?.points).toEqual([{ timestamp: 1000, value: 1 }])
    store.redo()
    expect(useDrawings.getState().drawings[0]?.points).toEqual([{ timestamp: 2000, value: 5 }])
    store.undo()
    store.undo()
    store.undo()
    expect(ids()).toEqual([])
    store.undo() // nothing left: no-op
    expect(ids()).toEqual([])
  })

  it('drops the redo branch after a new edit', () => {
    const store = useDrawings.getState()
    store.add(drawing('a'))
    store.undo()
    store.add(drawing('b'))
    store.redo()
    expect(ids()).toEqual(['b'])
  })

  it('does not record a move that changed nothing', () => {
    const store = useDrawings.getState()
    store.add(drawing('a'))
    store.updatePoints('a', [{ timestamp: 1000, value: 1 }])
    expect(useDrawings.getState().past).toHaveLength(1)
  })

  it('clear is undoable and clears the selection', () => {
    const store = useDrawings.getState()
    store.add(drawing('a'))
    store.select('a')
    store.clear()
    expect(ids()).toEqual([])
    expect(useDrawings.getState().selectedId).toBeNull()
    store.undo()
    expect(ids()).toEqual(['a'])
  })
})

describe('drawing style, text and lock', () => {
  it('changes a drawing in one undo step and merges style changes', () => {
    const store = useDrawings.getState()
    store.add(drawing('a'))
    store.update('a', { style: { color: '#F23645' } })
    store.update('a', { style: { width: 3 } })
    store.update('a', { locked: true })
    expect(useDrawings.getState().drawings[0]).toMatchObject({ style: { color: '#F23645', width: 3 }, locked: true })
    store.undo()
    expect(useDrawings.getState().drawings[0]?.locked).toBeUndefined()
    store.undo()
    expect(useDrawings.getState().drawings[0]?.style).toEqual({ color: '#F23645' })
  })

  it('does not record a change that changed nothing', () => {
    const store = useDrawings.getState()
    store.add({ ...drawing('a'), text: 'BOS' })
    const before = useDrawings.getState().past.length
    store.update('a', { text: 'BOS' })
    store.update('missing', { text: 'x' })
    expect(useDrawings.getState().past.length).toBe(before)
  })
})
