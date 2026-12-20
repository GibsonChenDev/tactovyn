import { beforeEach, describe, expect, it } from 'vitest'
import { FIB_RETRACEMENT_LEVELS } from './drawingMath'
import { useFibSettings } from './fibSettings'

describe('useFibSettings', () => {
  beforeEach(() => useFibSettings.getState().reset())

  it('adds and removes ratios, keeping them sorted', () => {
    const { toggleLevel } = useFibSettings.getState()
    toggleLevel(1.618)
    toggleLevel(0.236)
    expect(useFibSettings.getState().levels).toEqual([0, 0.382, 0.5, 0.618, 0.786, 1, 1.618])
  })

  it('never removes the last ratio', () => {
    useFibSettings.getState().setLevels([0.618])
    useFibSettings.getState().toggleLevel(0.618)
    expect(useFibSettings.getState().levels).toEqual([0.618])
  })

  it('reset restores the defaults and stops extending', () => {
    useFibSettings.getState().setExtendRight(true)
    useFibSettings.getState().setLevels([0.5])
    useFibSettings.getState().reset()
    expect(useFibSettings.getState()).toMatchObject({ levels: [...FIB_RETRACEMENT_LEVELS], extendRight: false })
  })
})
