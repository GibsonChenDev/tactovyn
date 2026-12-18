import type { Order, Side, Trade } from '@/shared/api/client'

export const SIDE_LABEL: Record<Side, string> = { BUY: '買', SELL: '賣' }
export const TYPE_LABEL: Record<Order['type'], string> = { MARKET: '市價', LIMIT: '限價' }

export const ORDER_STATE_LABEL: Record<Order['state'], string> = {
  PENDING: '待成交',
  FILLED: '已成交',
  CANCELLED: '已撤單',
  REJECTED: '已拒絕',
  EXPIRED_AT_END: '到期未成交',
}

const ORDER_REASON: Record<string, string> = {
  INSUFFICIENT_MARGIN: '成交時可用保證金不足',
  EQUITY_NOT_POSITIVE: '成交時淨值已不大於 0',
  NO_FILL_BEFORE_END: '回測結束前沒有成交',
  CANCELLED_BY_USER: '由你撤單',
}

export function orderReason(order: Order): string {
  return order.reason ? (ORDER_REASON[order.reason] ?? order.reason) : ''
}

export const EXIT_LABEL: Record<NonNullable<Trade['exit_reason']>, string> = {
  SL: '停損',
  TP: '停利',
  MANUAL: '手動平倉',
}
