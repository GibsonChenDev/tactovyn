import { create } from 'zustand'

/** A horizontal price level the order ticket is still editing, shown on the charts. */
export interface DraftLine {
  kind: 'limit' | 'sl' | 'tp'
  price: number
  /** Empties the ticket's field, which takes the line off the charts. */
  clear: () => void
}

interface PricePick {
  /** What is being picked, for the hint line: 停損價, 停利價, 限價. */
  label: string
  onPick: (price: number) => void
  /** Puts back what the field held before `onPick`. */
  undo: () => void
}

interface TradingUiState {
  /** Set while the user is choosing a price by clicking a chart. */
  pricePick: PricePick | null
  /** The price just picked, while Esc can still take it back. */
  picked: Pick<PricePick, 'label' | 'undo'> | null
  draftLines: DraftLine[]
  /** Pending order the user asked to cancel, until they confirm or back out. */
  cancelOrderId: number | null
  /** Trade highlighted on the charts and in the tables. */
  selectedTradeId: number | null
  startPricePick: (pick: PricePick) => void
  cancelPricePick: () => void
  finishPricePick: (price: number) => void
  undoPick: () => void
  /** Something else happened since the pick: Esc no longer means "take it back". */
  forgetPick: () => void
  setDraftLines: (lines: DraftLine[]) => void
  askCancelOrder: (id: number | null) => void
  selectTrade: (id: number | null) => void
}

/** Transient UI state of the trading panels. Nothing here is sent to the server. */
export const useTradingUi = create<TradingUiState>((set, get) => ({
  pricePick: null,
  picked: null,
  draftLines: [],
  cancelOrderId: null,
  selectedTradeId: null,
  startPricePick: (pricePick) => set({ pricePick, picked: null }),
  cancelPricePick: () => set({ pricePick: null }),
  finishPricePick: (price) => {
    const pick = get().pricePick
    if (!pick) return
    pick.onPick(price)
    // Last, because filling the field counts as an edit and forgets the pick before.
    set({ pricePick: null, picked: { label: pick.label, undo: pick.undo } })
  },
  undoPick: () => {
    get().picked?.undo()
    set({ picked: null })
  },
  forgetPick: () => set({ picked: null }),
  setDraftLines: (draftLines) => set({ draftLines }),
  askCancelOrder: (cancelOrderId) => set({ cancelOrderId }),
  selectTrade: (selectedTradeId) => set({ selectedTradeId }),
}))
