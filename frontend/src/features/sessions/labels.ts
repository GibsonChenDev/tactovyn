import type { BacktestSession, SessionMode, SessionNotice, Strategy } from '@/shared/api/client'

export const MODE_LABEL: Record<SessionMode, string> = { MANUAL: '人工回放', AUTO: '自動回測' }

export const MODE_DESCRIPTION: Record<SessionMode, string> = {
  MANUAL: '像看盤一樣逐步播放歷史行情，由你決定進出場。',
  AUTO: '依策略訊號與設定好的停損停利規則，自動跑完整段期間。',
}

const STATE_LABEL: Record<string, string> = {
  CREATED: '尚未開始',
  DRAFT: '尚未執行',
  RUNNING: '執行中',
  PAUSED: '已暫停',
  QUEUED: '排隊中',
  COMPLETED: '已完成',
  FAILED: '失敗',
  CANCELLED: '已取消',
}

export function stateLabel(state: string): string {
  return STATE_LABEL[state] ?? state
}

export function strategyLabel(
  config: Pick<BacktestSession['config'], 'strategy_id' | 'strategy_version'>,
  strategies: Strategy[] | undefined,
): string {
  const known = strategies?.find((s) => s.id === config.strategy_id && s.version === config.strategy_version)
  return `${known?.display_name ?? config.strategy_id} v${config.strategy_version}`
}

type Timeframes = { anchor_timeframe: string; confirm_timeframe: string }

/** A one-timeframe strategy stores the same timeframe twice (a second one must be smaller). */
export function isSingleTimeframe(config: Timeframes): boolean {
  return config.anchor_timeframe === config.confirm_timeframe
}

/** "1H／30m", or just "1H" for a one-timeframe strategy. */
export function timeframesLabel(config: Timeframes): string {
  return isSingleTimeframe(config) ? config.anchor_timeframe : `${config.anchor_timeframe}／${config.confirm_timeframe}`
}

const ROLE_LABEL: Record<string, string> = { anchor: '主週期', confirm: '次週期' }

/** Plain-language text for a data notice attached to a session. */
export function noticeText(notice: SessionNotice): string {
  const detail = notice.detail
  switch (notice.code) {
    case 'WARMUP_SHORT':
      return `${ROLE_LABEL[String(detail.role)] ?? ''} ${String(detail.timeframe)} 在起日之前只有 ${String(detail.available)} 根 K 線（目標 ${String(detail.target)} 根），策略會較晚才開始判斷。`
    case 'UNEXPECTED_GAPS':
      return `回測期間有 ${String(detail.count)} 處非預期的報價中斷，中斷期間沒有 K 線與成交。`
    case 'SYNTHETIC_DATA':
      return '這個回測使用合成資料，不是真實行情，結果不代表市場表現。'
    case 'DATASET_CHANGED':
      return '行情資料在建立這個回測之後有變動，結果可能無法與先前一致。'
    case 'DATASET_MISSING':
      return '這個回測使用的行情資料已不在這台電腦上，無法顯示圖表。'
    default:
      return notice.code
  }
}
