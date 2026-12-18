import { describe, expect, it } from 'vitest'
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
      ['exit', 2000, '−30.20', 'loss'],
    ])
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
    const layer = buildTradeLayer({ quote: null, account, orders: [order({})], trades }, [{ kind: 'sl', price: 1.09 }], 2)
    expect(layer.lines.find((l) => l.id === 'draft-sl')).toMatchObject({ draft: true, dim: false, label: '草稿 停損' })
    expect(layer.lines.filter((l) => l.dim).map((l) => l.id)).toEqual(['order-5', 'trade-1-entry', 'trade-1-sl', 'trade-1-tp'])
    expect(layer.marks.map((m) => [m.id, m.dim])).toEqual([
      ['trade-2-in', false],
      ['trade-1-in', true],
    ])
  })

  it('draws only drafts while the account is still loading', () => {
    expect(buildTradeLayer(undefined, [{ kind: 'tp', price: 2 }], null)).toEqual({
      lines: [{ id: 'draft-tp', kind: 'tp', price: 2, label: '草稿 停利', draft: true, dim: false }],
      marks: [],
    })
  })
})
