import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import { barFeeds } from '@/features/chart/barFeed'
import { api, type AutoJob, type BacktestSession, type JobResponse } from '@/shared/api/client'

export interface AutoRun {
  /** Undefined while loading, null when the session has never been run. */
  job: AutoJob | null | undefined
  error: string | null
  /** A start or cancel request is being sent. */
  busy: boolean
  start: () => void
  cancel: () => void
}

const active = (job: AutoJob | null | undefined) => job?.state === 'QUEUED' || job?.state === 'RUNNING'

/**
 * The run of an automatic backtest. Progress comes from asking the server; nothing here
 * estimates it. When the run completes, everything shown for the session is loaded again,
 * because the whole result appears at once.
 */
export function useAutoJob(session: BacktestSession): AutoRun {
  const queryClient = useQueryClient()
  const enabled = session.mode === 'AUTO'
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const query = useQuery({
    queryKey: ['job', session.id],
    queryFn: () => api.job(session.id),
    enabled,
    refetchInterval: (q) => (active(q.state.data?.job) ? 700 : false),
  })
  const response = query.data

  // The session's state and clock change with the run; keep the shared copy current.
  const seenState = useRef<string | null>(null)
  useEffect(() => {
    if (!response) return
    queryClient.setQueryData(['session', session.id], response.session)
    const state = response.job?.state ?? 'NONE'
    if (seenState.current !== null && seenState.current !== state && state === 'COMPLETED') {
      void queryClient.invalidateQueries({ queryKey: ['trading', session.id] })
      void queryClient.invalidateQueries({ queryKey: ['strategy', session.id] })
      void queryClient.invalidateQueries({ queryKey: ['intents', session.id] })
      void queryClient.invalidateQueries({ queryKey: ['sessions'] })
      for (const feed of barFeeds.values()) {
        feed.syncedTo = null
        feed.reload()
      }
    }
    seenState.current = state
  }, [response, queryClient, session.id])

  const act = useCallback(
    async (send: () => Promise<JobResponse>) => {
      setBusy(true)
      setError(null)
      try {
        queryClient.setQueryData(['job', session.id], await send())
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : '操作失敗。')
        void queryClient.invalidateQueries({ queryKey: ['job', session.id] })
      } finally {
        setBusy(false)
      }
    },
    [queryClient, session.id],
  )

  return {
    job: enabled ? (response ? response.job : undefined) : null,
    error: error ?? (query.error ? query.error.message : null),
    busy,
    start: () => void act(() => api.runSession(session.id)),
    cancel: () => void act(() => api.cancelJob(session.id)),
  }
}
