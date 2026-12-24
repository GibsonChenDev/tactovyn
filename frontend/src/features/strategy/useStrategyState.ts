import { useQuery, type QueryClient } from '@tanstack/react-query'
import { api, type StrategyState } from '@/shared/api/client'

const key = (sessionId: string) => ['strategy', sessionId] as const

const wholeKey = (sessionId: string) => [...key(sessionId), 'whole'] as const

/** More events than this and the workspace asks for them a stretch at a time: 1m over years has over 100,000. */
const EVENTS_AT_ONCE = 20_000

/** What the session's strategy has reported up to the replay clock, for the workspace. */
export function useStrategyState(sessionId: string) {
  return useQuery({ queryKey: key(sessionId), queryFn: () => api.strategyState(sessionId, EVENTS_AT_ONCE), staleTime: Infinity })
}

/** The same with every event, however many, for the report. */
export function useWholeStrategyState(sessionId: string) {
  return useQuery({ queryKey: wholeKey(sessionId), queryFn: () => api.strategyState(sessionId), staleTime: Infinity })
}

/** The timeframes whose structure came with the backtest; older uploaded reports do not list them. */
export function storedTimeframes(state: StrategyState): string[] {
  return state.timeframes?.length ? state.timeframes : [state.anchor_timeframe]
}

/** Whether the structure on a timeframe is asked for a stretch at a time instead of being in `state.events`. */
export function isOnRequest(state: StrategyState, timeframe: string): boolean {
  return !!state.any_timeframe && (!!state.events_left_out || !storedTimeframes(state).includes(timeframe))
}

/** Fold the events one replay step made known into what is already loaded. */
export function mergeStep(known: StrategyState | undefined, step: StrategyState): StrategyState | undefined {
  // Without the earlier events a step alone would be an incomplete history.
  if (!known || known.cursor_utc_ms > step.cursor_utc_ms) return known
  if (known.events_left_out) return { ...step, events: [], events_left_out: true }
  const seen = new Set(known.events.map((event) => event.id))
  return { ...step, events: [...known.events, ...step.events.filter((event) => !seen.has(event.id))] }
}

export function applyStrategyStep(queryClient: QueryClient, sessionId: string, step: StrategyState): void {
  queryClient.removeQueries({ queryKey: wholeKey(sessionId) })
  const known = queryClient.getQueryData<StrategyState>(key(sessionId))
  if (known) queryClient.setQueryData(key(sessionId), mergeStep(known, step))
  else void queryClient.invalidateQueries({ queryKey: key(sessionId) })
}
