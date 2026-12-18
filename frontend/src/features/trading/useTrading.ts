import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import type { Replay } from '@/features/replay/useReplay'
import {
  api,
  ApiError,
  type BacktestSession,
  type CommandEnvelope,
  type OrderDraft,
  type Trading,
  type TradingResponse,
} from '@/shared/api/client'

export type CommandResult = { ok: true; trading: Trading; session: BacktestSession } | { ok: false; message: string }

export interface TradingApi {
  data: Trading | undefined
  error: Error | null
  /** A command is being sent. */
  busy: boolean
  submit: (draft: OrderDraft) => Promise<CommandResult>
  cancelOrder: (orderId: number) => Promise<CommandResult>
  closeTrade: (tradeId: number) => Promise<CommandResult>
}

/**
 * The session's simulated account and the commands that change it.
 *
 * Every command first stops the replay and waits for the step in flight, so it is issued
 * against the position the user is looking at. A command whose answer never arrived is
 * sent again under the same id when the user retries; the server applies it at most once.
 */
export function useTrading(session: BacktestSession, replay: Replay): TradingApi {
  const queryClient = useQueryClient()
  const [busy, setBusy] = useState(false)
  const unanswered = useRef(new Map<string, string>())
  const haltRef = useRef(replay.halt)
  useEffect(() => {
    haltRef.current = replay.halt
  })

  const query = useQuery({
    queryKey: ['trading', session.id],
    queryFn: async () => (await api.trading(session.id)).trading,
    enabled: session.mode === 'MANUAL',
    staleTime: Infinity, // replay steps and commands keep it current
  })

  const run = useCallback(
    async (key: string, send: (command: CommandEnvelope) => Promise<TradingResponse>): Promise<CommandResult> => {
      setBusy(true)
      try {
        await haltRef.current()
        const current = queryClient.getQueryData<BacktestSession>(['session', session.id]) ?? session
        const commandId = unanswered.current.get(key) ?? crypto.randomUUID()
        unanswered.current.set(key, commandId)
        const result = await send({ command_id: commandId, expected_revision: current.revision })
        unanswered.current.delete(key)
        queryClient.setQueryData(['session', session.id], result.session)
        queryClient.setQueryData(['trading', session.id], result.trading)
        return { ok: true, trading: result.trading, session: result.session }
      } catch (cause) {
        const rejected = cause instanceof ApiError && cause.status >= 400 && cause.status < 500
        if (rejected) {
          // A definite no: this command will never apply, so a retry is a new command.
          unanswered.current.delete(key)
          if (cause.status === 409) {
            void queryClient.invalidateQueries({ queryKey: ['session', session.id] })
            void queryClient.invalidateQueries({ queryKey: ['trading', session.id] })
          }
        }
        const message =
          cause instanceof ApiError && cause.code === 'REVISION_CONFLICT'
            ? '這個回測已在別的視窗變動，已更新到最新狀態，請再確認一次。'
            : cause instanceof Error
              ? cause.message
              : '操作失敗。'
        return { ok: false, message }
      } finally {
        setBusy(false)
      }
    },
    [queryClient, session],
  )

  return {
    data: query.data,
    error: query.error,
    busy,
    submit: (draft) => run(`order:${JSON.stringify(draft)}`, (command) => api.submitOrder(session.id, command, draft)),
    cancelOrder: (orderId) => run(`cancel:${orderId}`, (command) => api.cancelOrder(session.id, orderId, command)),
    closeTrade: (tradeId) => run(`close:${tradeId}`, (command) => api.closeTrade(session.id, tradeId, command)),
  }
}
