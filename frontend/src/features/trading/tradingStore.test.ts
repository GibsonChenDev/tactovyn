import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useTradingUi } from './tradingStore'

const ui = () => useTradingUi.getState()

beforeEach(() => {
  useTradingUi.setState({ pricePick: null, picked: null })
})

describe('picking a price from a chart', () => {
  it('hands over one price, which can then be taken back once', () => {
    const undo = vi.fn()
    // Filling a field is an edit, and every edit of the ticket forgets the last pick.
    const onPick = vi.fn(() => ui().forgetPick())
    ui().startPricePick({ label: '停損價', onPick, undo })
    ui().finishPricePick(1.0825)
    expect(onPick).toHaveBeenCalledExactlyOnceWith(1.0825)
    expect(ui().pricePick).toBeNull()
    expect(ui().picked?.label).toBe('停損價')
    ui().finishPricePick(1.09) // nothing is being picked any more
    expect(onPick).toHaveBeenCalledOnce()

    ui().undoPick()
    ui().undoPick()
    expect(undo).toHaveBeenCalledOnce()
    expect(ui().picked).toBeNull()
  })

  it('leaves the ticket alone when cancelled, or when something was edited since', () => {
    const undo = vi.fn()
    const pick = { label: '停利價', onPick: vi.fn(), undo }
    ui().startPricePick(pick)
    ui().cancelPricePick()
    ui().undoPick()
    ui().startPricePick(pick)
    ui().finishPricePick(1.1)
    ui().forgetPick()
    ui().undoPick()
    expect(pick.onPick).toHaveBeenCalledOnce()
    expect(undo).not.toHaveBeenCalled()
  })
})
