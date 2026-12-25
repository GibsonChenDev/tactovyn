/**
 * Structure on timeframes a backtest does not store. The server works it out for the stretch
 * of time asked for; here time is cut into pages with fixed edges, so what a chart and the
 * list below it ask for is shared and what has been loaded is not asked for again.
 */
import { useQueries, useQueryClient, type QueryClient, type UseQueryResult } from '@tanstack/react-query'
import { useEffect, useMemo } from 'react'
import { TIMEFRAME_MS, type Timeframe } from '@/features/chart/timeframes'
import { api, type Structure } from '@/shared/api/client'
import type { StructureSource } from './structureLayer'

const PAGE_BARS = 4000
/** A swing is known some bars after it formed, and a sweep only when the trend has gone on. */
const KNOWN_LATER_BARS = 500
/** An order block can have been there for long. One that has ended is named in full at its end as well. */
const STANDS_FOR_BARS = 500

const pageMs = (timeframe: Timeframe) => PAGE_BARS * TIMEFRAME_MS[timeframe]
const pageEnd = (timeframe: Timeframe, page: number) => (page + 1) * pageMs(timeframe)

/** The page of what became known at `utcMs`; a page includes its end and not its start. */
export function pageOf(timeframe: Timeframe, utcMs: number): number {
  return Math.max(0, Math.ceil(utcMs / pageMs(timeframe)) - 1)
}

/** When a page starts, UTC ms. */
export const pageStart = (timeframe: Timeframe, page: number) => page * pageMs(timeframe)

/** First and last page with the structure of the bars from `from` to `to`, as known at `cursor`. */
export function pagesFor(timeframe: Timeframe, range: { from: number; to: number | null }, cursor: number): [number, number] {
  const known = range.to === null ? cursor : Math.min(cursor, range.to + KNOWN_LATER_BARS * TIMEFRAME_MS[timeframe])
  const last = pageOf(timeframe, known)
  const earlier = Math.max(0, range.from - STANDS_FOR_BARS * TIMEFRAME_MS[timeframe])
  return [Math.min(pageOf(timeframe, earlier + 1), last), last]
}

const key = (sessionId: string, timeframe: string) => ['structure', sessionId, timeframe] as const

/** Fold what one replay step made known into a page that was complete up to where the step began. */
export function mergeStructureStep(known: Structure, step: Structure, end: number): Structure {
  const from = known.known_until_utc_ms
  if (from >= end || from >= step.known_until_utc_ms || from < step.from_utc_ms) return known
  const until = Math.min(step.known_until_utc_ms, end)
  const fresh = step.events.filter((event) => event.detected_at_utc_ms > from && event.detected_at_utc_ms <= until)
  return {
    ...known,
    known_until_utc_ms: until,
    events: fresh.length ? [...known.events, ...fresh] : known.events,
    pending_swings: step.pending_swings,
  }
}

export function applyStructureStep(queryClient: QueryClient, sessionId: string, steps: Record<string, Structure>): void {
  for (const [timeframe, step] of Object.entries(steps)) {
    for (const [queryKey, known] of queryClient.getQueriesData<Structure>({ queryKey: key(sessionId, timeframe) })) {
      if (!known) continue
      const merged = mergeStructureStep(known, step, pageEnd(timeframe as Timeframe, Number(queryKey[3])))
      if (merged !== known) queryClient.setQueryData(queryKey, merged)
    }
  }
}

function together(results: UseQueryResult<Structure>[]) {
  return { pages: results.map((result) => result.data), error: results.find((result) => result.error)?.error ?? null }
}

export interface StructurePages extends StructureSource {
  /** Every page asked for has arrived. */
  ready: boolean
  /** There are bars before the first page. */
  hasOlder: boolean
  error: Error | null
}

/** Pages `first` to `last` of the structure on `timeframe`, kept up to the replay position; null asks for nothing. */
export function useStructurePages(sessionId: string, timeframe: Timeframe, wanted: [number, number] | null, cursor: number): StructurePages {
  const queryClient = useQueryClient()
  const [first, last] = wanted ?? [0, -1]
  const numbers = useMemo(() => Array.from({ length: last - first + 1 }, (_, at) => first + at), [first, last])
  const { pages, error } = useQueries({
    queries: numbers.map((page) => {
      const queryKey = [...key(sessionId, timeframe), page]
      return {
        queryKey,
        queryFn: async () => {
          const fresh = await api.structure(sessionId, timeframe, pageStart(timeframe, page), pageEnd(timeframe, page))
          // Replay steps may have carried the page further than this answer reaches.
          const known = queryClient.getQueryData<Structure>(queryKey)
          return known && known.known_until_utc_ms > fresh.known_until_utc_ms ? known : fresh
        },
        staleTime: Infinity,
      }
    }),
    combine: together,
  })

  // A page read at an earlier replay position, and not carried on by the steps since, is behind.
  useEffect(() => {
    pages.forEach((page, at) => {
      const number = numbers[at]
      if (!page || number === undefined || page.known_until_utc_ms >= Math.min(cursor, pageEnd(timeframe, number))) return
      void queryClient.refetchQueries({ queryKey: [...key(sessionId, timeframe), number], exact: true }, { cancelRefetch: false })
    })
  }, [pages, numbers, cursor, queryClient, sessionId, timeframe])

  return useMemo(() => {
    const loaded = pages.filter((page) => page !== undefined)
    const newest = numbers.at(-1) === pageOf(timeframe, cursor) ? pages.at(-1) : undefined
    return {
      events: loaded.length === 1 ? loaded[0]!.events : loaded.flatMap((page) => page.events),
      // The extreme being followed belongs to the replay position, so only its page has one.
      pending_swings: newest?.pending_swings ?? [],
      ready: loaded.length === numbers.length,
      hasOlder: pages[0]?.has_older ?? false,
      error,
    }
  }, [pages, numbers, timeframe, cursor, error])
}
