import type { BacktestSession } from '@/shared/api/client'

/** The frozen execution policy in one line, e.g. "固定停損 30 pips · 停利 2R · 每筆風險 3%". */
export function policyText(config: BacktestSession['config']): string {
  const { execution, account } = config
  const stop =
    execution.sl_mode === 'FIXED_PIPS'
      ? `固定停損 ${trim(execution.sl_pips ?? '')} pips`
      : Number(execution.sl_buffer_pips) > 0
        ? `結構停損（外加 ${trim(execution.sl_buffer_pips)} pips）`
        : '結構停損'
  return `${stop} · 停利 ${trim(execution.tp_rr)}R · 每筆風險 ${trim(account.risk_pct)}%`
}

/** "30.0" → "30", "1.50" → "1.5"; the stored decimals carry no meaning for display. */
export function trim(value: string): string {
  return value.includes('.') ? value.replace(/0+$/, '').replace(/\.$/, '') : value
}
