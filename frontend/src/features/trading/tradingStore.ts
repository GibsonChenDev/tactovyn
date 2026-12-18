import { create } from 'zustand'

/** A horizontal price level the order ticket is still editing, shown on the charts. */
export interface DraftLine {
  kind: 'limit' | 'sl' | 'tp'
  price: number
}

interface PricePick {
  /** What is being picked, for the hint line: 停損價, 停利價, 限價. */
  label: string
  onPick: (price: number) => void
}

interface TradingUiState {
  /** Set while the user is choosing a price by clicking a chart. */
  pricePick: PricePick | null
  draftLines: DraftLine[]
  /** Trade highlighted on the charts and in the tables. */
  selectedTradeId: number | null
  startPricePick: (pick: PricePick) => void
  cancelPricePick: () => void
  setDraftLines: (lines: DraftLine[]) => void
  selectTrade: (id: number | null) => void
}

/** Transient UI state of the trading panels. Nothing here is sent to the server. */
export const useTradingUi = create<TradingUiState>((set) => ({
  pricePick: null,
  draftLines: [],
  selectedTradeId: null,
  startPricePick: (pricePick) => set({ pricePick }),
  cancelPricePick: () => set({ pricePick: null }),
  setDraftLines: (draftLines) => set({ draftLines }),
  selectTrade: (selectedTradeId) => set({ selectedTradeId }),
}))
