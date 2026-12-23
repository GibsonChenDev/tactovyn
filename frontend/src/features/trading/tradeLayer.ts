/** What the charts draw for the account: price levels and entry/exit marks. */
import type { Trading } from '@/shared/api/client'
import { formatSignedMoney } from './format'
import { EXIT_LABEL, SIDE_LABEL } from './labels'
import type { DraftLine } from './tradingStore'

export type LineKind = 'entry' | 'sl' | 'tp' | 'limit'
export type Tone = 'profit' | 'loss' | 'neutral'

export interface TradeLine {
  id: string
  kind: LineKind
  price: number
  label: string
  /** Not yet sent: a level being typed into the order ticket. */
  draft: boolean
  dim: boolean
  /** Set when the line can be taken off the chart by its ×. */
  cancel?: () => void
}

export interface TradeMark {
  id: string
  kind: 'entry' | 'exit'
  side: 'BUY' | 'SELL'
  timestamp: number
  price: number
  text: string
  tone: Tone
  dim: boolean
}

/** One trade as a block: from its fill to its close, between its stop and its target. */
export interface TradeBox {
  id: string
  side: 'BUY' | 'SELL'
  entryTimestamp: number
  entryPrice: number
  /** Null while the position is open: the block runs to the replay position. */
  exitTimestamp: number | null
  exitPrice: number | null
  slPrice: number
  tpPrice: number
  /** The exit is where the price path of the trade ended; its colour is the result. */
  tone: Tone
  dim: boolean
  /** Chosen in the table: its price labels are always shown. */
  selected: boolean
}

export interface TradeLayer {
  lines: TradeLine[]
  marks: TradeMark[]
  boxes: TradeBox[]
}

export const EMPTY_LAYER: TradeLayer = { lines: [], marks: [], boxes: [] }

/** Short enough to sit beside a candle. */
const EXIT_SHORT: Record<keyof typeof EXIT_LABEL, string> = { SL: EXIT_LABEL.SL, TP: EXIT_LABEL.TP, MANUAL: '平倉' }

/** Marks are drawn for the most recent trades only; the tables list all of them. */
const MAX_MARKED_TRADES = 200

const DRAFT_LABEL: Record<DraftLine['kind'], string> = { limit: '草稿 限價', sl: '草稿 停損', tp: '草稿 停利' }

/** `cancelOrder` asks to cancel a pending order; left out when orders cannot be cancelled. */
export function buildTradeLayer(
  trading: Trading | undefined,
  drafts: DraftLine[],
  selectedTradeId: number | null,
  cancelOrder?: (orderId: number) => void,
): TradeLayer {
  const lines: TradeLine[] = drafts.map((draft) => ({
    id: `draft-${draft.kind}`,
    kind: draft.kind,
    price: draft.price,
    label: DRAFT_LABEL[draft.kind],
    draft: true,
    dim: false,
    cancel: draft.clear,
  }))
  const marks: TradeMark[] = []
  const boxes: TradeBox[] = []
  if (!trading) return { lines, marks, boxes }
  const dimmed = (tradeId: number | null) => selectedTradeId !== null && selectedTradeId !== tradeId

  for (const order of trading.orders) {
    if (order.state !== 'PENDING' || order.limit_price === null) continue
    lines.push({
      id: `order-${order.id}`,
      kind: 'limit',
      price: Number(order.limit_price),
      label: `#${order.id} 限價${SIDE_LABEL[order.side]} ${order.lots} 手`,
      draft: false,
      dim: dimmed(null),
      cancel: cancelOrder && (() => cancelOrder(order.id)),
    })
  }
  for (const trade of trading.trades.slice(0, MAX_MARKED_TRADES)) {
    const dim = dimmed(trade.id)
    if (trade.state === 'OPEN') {
      lines.push(
        { id: `trade-${trade.id}-entry`, kind: 'entry', price: Number(trade.entry_price), label: `#${trade.id} ${SIDE_LABEL[trade.side]} ${trade.lots} 手`, draft: false, dim },
        { id: `trade-${trade.id}-sl`, kind: 'sl', price: Number(trade.sl_price), label: `#${trade.id} 停損`, draft: false, dim },
        { id: `trade-${trade.id}-tp`, kind: 'tp', price: Number(trade.tp_price), label: `#${trade.id} 停利`, draft: false, dim },
      )
    }
    const closed = trade.exit_ts_ms !== null && trade.exit_price !== null
    const pnl = Number(trade.pnl ?? 0)
    const tone: Tone = !closed ? 'neutral' : pnl > 0 ? 'profit' : pnl < 0 ? 'loss' : 'neutral'
    boxes.push({
      id: `trade-${trade.id}-box`,
      side: trade.side,
      entryTimestamp: trade.entry_ts_ms,
      entryPrice: Number(trade.entry_price),
      exitTimestamp: closed ? trade.exit_ts_ms : null,
      exitPrice: closed ? Number(trade.exit_price) : null,
      slPrice: Number(trade.sl_price),
      tpPrice: Number(trade.tp_price),
      tone,
      dim,
      selected: selectedTradeId === trade.id,
    })
    marks.push({
      id: `trade-${trade.id}-in`,
      kind: 'entry',
      side: trade.side,
      timestamp: trade.entry_ts_ms,
      price: Number(trade.entry_price),
      text: `#${trade.id}`,
      tone: 'neutral',
      dim,
    })
    if (trade.exit_ts_ms !== null && trade.exit_price !== null) {
      marks.push({
        id: `trade-${trade.id}-out`,
        kind: 'exit',
        side: trade.side,
        timestamp: trade.exit_ts_ms,
        price: Number(trade.exit_price),
        text: `${trade.exit_reason ? `${EXIT_SHORT[trade.exit_reason]} ` : ''}${formatSignedMoney(trade.pnl)}`,
        tone,
        dim,
      })
    }
  }
  return { lines, marks, boxes }
}
