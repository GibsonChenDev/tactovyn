import { describe, expect, it, vi } from 'vitest'
import type { Order, Trade, Trading } from '@/shared/api/client'
import { buildTradeLayer } from './tradeLayer'

const account = {} as Trading['account']

function trade(overrides: Partial<Trade>): Trade {
  return {
    id: 1,
    order_id: 1,
    side: 'BUY',
    state: 'OPEN',
    lots: '0.10',
    entry_price: '1.10000',
    entry_ts_ms: 1000,
    sl_price: '1.09700',
    tp_price: '1.10600',
    margin: '110.00',
    initial_risk: '30.00',
    close_requested: false,
    exit_price: null,
    exit_ts_ms: null,
    exit_reason: null,
    pnl: null,
    pips: null,
    r_multiple: null,
    unrealized_pnl: '1.00',
    end_price: null,
    end_unrealized_pnl: null,
    ...overrides,
  }
}

function order(overrides: Partial<Order>): Order {
  return {
    id: 5,
    side: 'SELL',
    type: 'LIMIT',
    state: 'PENDING',
    reason: null,
    lots: '0.20',
    limit_price: '1.10500',
    sl_price: '1.10800',
    tp_price: '1.09900',
    expected_entry_price: '1.10500',
    ref_bid: '1.10000',
    ref_ask: '1.10002',
    planned_risk: '60.00',
    submitted_at_ms: 500,
    resolved_at_ms: null,
    trade_id: null,
    source: 'MANUAL',
    signal_id: null,
    ...overrides,
  }
}

describe('buildTradeLayer', () => {
  it('draws entry, stop and target for an open position and a mark at its fill', () => {
    const layer = buildTradeLayer({ quote: null, account, orders: [], trades: [trade({})] }, [], null)
    expect(layer.lines.map((l) => [l.kind, l.price, l.label])).toEqual([
      ['entry', 1.1, '#1 買 0.10 手'],
      ['sl', 1.097, '#1 停損'],
      ['tp', 1.106, '#1 停利'],
    ])
    expect(layer.marks).toEqual([
      { id: 'trade-1-in', kind: 'entry', side: 'BUY', timestamp: 1000, price: 1.1, text: '#1', tone: 'neutral', dim: false },
    ])
  })

  it('keeps only marks for a closed trade, with its result at the exit', () => {
    const closed = trade({ state: 'CLOSED', exit_price: '1.09700', exit_ts_ms: 2000, exit_reason: 'SL', pnl: '-30.20', unrealized_pnl: null })
    const layer = buildTradeLayer({ quote: null, account, orders: [], trades: [closed] }, [], null)
    expect(layer.lines).toEqual([])
    expect(layer.marks.map((m) => [m.kind, m.timestamp, m.text, m.tone])).toEqual([
      ['entry', 1000, '#1', 'neutral'],
      ['exit', 2000, '停損 −30.20', 'loss'],
    ])
  })

  it('gives every trade a block from its fill to its close, between its stop and its target', () => {
    const closed = trade({ id: 3, side: 'SELL', state: 'CLOSED', sl_price: '1.10300', tp_price: '1.09400', exit_price: '1.09400', exit_ts_ms: 2000, exit_reason: 'TP', pnl: '60.00', unrealized_pnl: null })
    const layer = buildTradeLayer({ quote: null, account, orders: [], trades: [closed, trade({})] }, [], 3)
    expect(layer.boxes).toEqual([
      { id: 'trade-3-box', side: 'SELL', entryTimestamp: 1000, entryPrice: 1.1, exitTimestamp: 2000, exitPrice: 1.094, slPrice: 1.103, tpPrice: 1.094, tone: 'profit', dim: false, selected: true },
      // Still open: no exit, so the block runs to the replay position; other trades step back.
      { id: 'trade-1-box', side: 'BUY', entryTimestamp: 1000, entryPrice: 1.1, exitTimestamp: null, exitPrice: null, slPrice: 1.097, tpPrice: 1.106, tone: 'neutral', dim: true, selected: false },
    ])
    expect(layer.marks.find((m) => m.id === 'trade-3-out')?.text).toBe('停利 +60.00')
  })

  it('labels a manual close as such', () => {
    const closed = trade({ state: 'CLOSED', exit_price: '1.10050', exit_ts_ms: 2000, exit_reason: 'MANUAL', pnl: '5.00', unrealized_pnl: null })
    const layer = buildTradeLayer({ quote: null, account, orders: [], trades: [closed] }, [], null)
    expect(layer.marks.at(-1)?.text).toBe('平倉 +5.00')
  })

  it('never invents an exit for a trade left open at the end', () => {
    const left = trade({ state: 'OPEN_AT_BACKTEST_END', end_price: '1.10100', end_unrealized_pnl: '10.00', unrealized_pnl: null })
    const layer = buildTradeLayer({ quote: null, account, orders: [], trades: [left] }, [], null)
    expect(layer.lines).toEqual([])
    expect(layer.marks.map((m) => m.kind)).toEqual(['entry'])
  })

  it('shows resting limit orders but not market, filled or cancelled ones', () => {
    const orders = [order({}), order({ id: 6, type: 'MARKET', limit_price: null }), order({ id: 7, state: 'CANCELLED' }), order({ id: 8, state: 'FILLED' })]
    const layer = buildTradeLayer({ quote: null, account, orders, trades: [] }, [], null)
    expect(layer.lines.map((l) => [l.id, l.label])).toEqual([['order-5', '#5 限價賣 0.20 手']])
  })

  it('shows the levels being typed and dims everything but the selected trade', () => {
    const trades = [trade({ id: 2 }), trade({ id: 1 })]
    const layer = buildTradeLayer({ quote: null, account, orders: [order({})], trades }, [{ kind: 'sl', price: 1.09, clear: () => {} }], 2)
    expect(layer.lines.find((l) => l.id === 'draft-sl')).toMatchObject({ draft: true, dim: false, label: '草稿 停損' })
    expect(layer.lines.filter((l) => l.dim).map((l) => l.id)).toEqual(['order-5', 'trade-1-entry', 'trade-1-sl', 'trade-1-tp'])
    expect(layer.marks.map((m) => [m.id, m.dim])).toEqual([
      ['trade-2-in', false],
      ['trade-1-in', true],
    ])
  })

  it('draws only drafts while the account is still loading', () => {
    const clear = () => {}
    expect(buildTradeLayer(undefined, [{ kind: 'tp', price: 2, clear }], null)).toEqual({
      lines: [{ id: 'draft-tp', kind: 'tp', price: 2, label: '草稿 停利', draft: true, dim: false, cancel: clear }],
      marks: [],
      boxes: [],
    })
  })

  it('lets drafts and pending orders be cancelled from their line, but not the levels of a position', () => {
    const clear = vi.fn()
    const cancelOrder = vi.fn()
    const trading = { quote: null, account, orders: [order({})], trades: [trade({})] }
    const layer = buildTradeLayer(trading, [{ kind: 'sl', price: 1.09, clear }], null, cancelOrder)
    expect(layer.lines.filter((l) => l.cancel).map((l) => l.id)).toEqual(['draft-sl', 'order-5'])
    for (const line of layer.lines) line.cancel?.()
    expect(clear).toHaveBeenCalledOnce()
    expect(cancelOrder).toHaveBeenCalledExactlyOnceWith(5)
    // A finished backtest passes no way to cancel an order.
    expect(buildTradeLayer(trading, [], null).lines.some((l) => l.cancel)).toBe(false)
  })
})
