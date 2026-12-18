import { useQuery, type QueryClient } from '@tanstack/react-query'
import { api, type StrategyState } from '@/shared/api/client'

const key = (sessionId: string) => ['strategy', sessionId] as const

/** What the session's strategy has reported up to the replay clock. */
export function useStrategyState(sessionId: string) {
  return useQuery({ queryKey: key(sessionId), queryFn: () => api.strategyState(sessionId), staleTime: Infinity })
}

/** Fold the events one replay step made known into what is already loaded. */
export function mergeStep(known: StrategyState | undefined, step: StrategyState): StrategyState | undefined {
  // Without the earlier events a step alone would be an incomplete history.
  if (!known || known.cursor_utc_ms > step.cursor_utc_ms) return known
  const seen = new Set(known.events.map((event) => event.id))
  return { ...step, events: [...known.events, ...step.events.filter((event) => !seen.has(event.id))] }
}

export function applyStrategyStep(queryClient: QueryClient, sessionId: string, step: StrategyState): void {
  const known = queryClient.getQueryData<StrategyState>(key(sessionId))
  if (known) queryClient.setQueryData(key(sessionId), mergeStep(known, step))
  else void queryClient.invalidateQueries({ queryKey: key(sessionId) })
}
