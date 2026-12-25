import { useMemo } from 'react'
import type { ChartRange } from '@/features/chart/chartRange'
import type { Timeframe } from '@/features/chart/timeframes'
import type { StrategyState } from '@/shared/api/client'
import type { MarkChoice } from './marks'
import { buildStructureLayer, EMPTY_STRUCTURE, type StructureLayer } from './structureLayer'
import { pagesFor, useStructurePages } from './structurePages'
import { isOnRequest } from './useStrategyState'

/** What one chart draws for the strategy: the structure of the timeframe it shows, in the stretch it shows. */
export function useChartStructure(
  sessionId: string,
  state: StrategyState | undefined,
  viewing: Timeframe,
  range: ChartRange | null,
  shown: boolean,
  marks?: MarkChoice,
): StructureLayer {
  const stored = !state || !isOnRequest(state, viewing)
  const fits = shown && range?.timeframe === viewing ? range : null
  const cursor = state?.cursor_utc_ms ?? 0
  const pages = useStructurePages(sessionId, viewing, fits && !stored ? pagesFor(viewing, fits, cursor) : null, cursor)
  const source = stored ? state : pages
  return useMemo(() => (fits ? buildStructureLayer(source, viewing, fits, { marks }) : EMPTY_STRUCTURE), [source, viewing, fits, marks])
}
