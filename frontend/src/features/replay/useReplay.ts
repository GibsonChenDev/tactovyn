import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import { applyAdvance, barFeeds } from '@/features/chart/barFeed'
import { applyStructureStep } from '@/features/strategy/structurePages'
import { applyStrategyStep } from '@/features/strategy/useStrategyState'
import type { Timeframe } from '@/features/chart/timeframes'
import { api, ApiError, type AdvanceRequest, type BacktestSession } from '@/shared/api/client'
import { readPref, savePref } from '@/shared/lib/prefs'
import { SPEEDS, stepUnits, type Speed } from './replayModel'

const UNIT_KEY = 'tactovyn.replayUnit'
const SPEED_KEY = 'tactovyn.replaySpeed'

/** The step last chosen, when this backtest offers it. */
function savedUnit(session: BacktestSession): Timeframe {
  const { anchor_timeframe, confirm_timeframe } = session.config
  const saved = readPref(UNIT_KEY)
  return stepUnits(anchor_timeframe as Timeframe, confirm_timeframe as Timeframe).find((u) => u === saved) ?? '1m'
}

function savedSpeed(): Speed {
  const saved = Number(readPref(SPEED_KEY))
  return SPEEDS.find((s) => s === saved) ?? 1
}

export interface Replay {
  playing: boolean
  /** A step is being sent or applied. */
  busy: boolean
  unit: Timeframe
  speed: Speed
  error: string | null
  canAdvance: boolean
  setUnit: (unit: Timeframe) => void
  setSpeed: (speed: Speed) => void
  play: () => void
  pause: () => void
  step: () => void
  /** Stops playing and resolves once no step is in flight, so a command can follow safely. */
  halt: () => Promise<void>
}

/**
 * Drives a manual session's replay clock.
 *
 * The clock lives on the server; this only asks it to move. Playing is a loop of single
 * steps, one request at a time, so play and step go through exactly the same path and a
 * fast replay cannot skip anything a slow one would process. A step that fails on the
 * network is sent again under the same command id, which the server applies at most once.
 */
export function useReplay(session: BacktestSession, viewing: readonly Timeframe[]): Replay {
  const queryClient = useQueryClient()
  const [playing, setPlaying] = useState(false)
  const [busy, setBusy] = useState(false)
  const [unit, setUnit] = useState<Timeframe>(() => savedUnit(session))
  const [speed, setSpeed] = useState<Speed>(savedSpeed)
  const [error, setError] = useState<string | null>(null)

  const latest = useRef({ session, viewing, unit, speed })
  useEffect(() => {
    latest.current = { session, viewing, unit, speed }
  })
  const inFlight = useRef(false)
  const running = useRef<Promise<unknown>>(Promise.resolve())
  /** The last command that got no definite answer; resent as-is before anything new. */
  const unanswered = useRef<AdvanceRequest | null>(null)

  const canAdvance = session.mode === 'MANUAL' && session.state !== 'COMPLETED'

  /** Returns true when another step may follow. */
  const stepOnce = useCallback(async (): Promise<boolean> => {
    const { session: current, viewing: timeframes, unit: stepUnit } = latest.current
    if (inFlight.current || current.mode !== 'MANUAL' || current.state === 'COMPLETED') return false
    inFlight.current = true
    setBusy(true)
    const request: AdvanceRequest = unanswered.current ?? {
      command_id: crypto.randomUUID(),
      expected_revision: current.revision,
      unit: stepUnit,
      count: 1,
      timeframes: [...new Set(timeframes)],
    }
    unanswered.current = request
    try {
      const result = await api.advance(current.id, request)
      unanswered.current = null
      applyAdvance(result)
      queryClient.setQueryData(['session', current.id], result.session)
      queryClient.setQueryData(['trading', current.id], result.trading)
      applyStrategyStep(queryClient, current.id, result.strategy)
      applyStructureStep(queryClient, current.id, result.structure)
      setError(null)
      return result.session.state !== 'COMPLETED'
    } catch (cause) {
      const rejected = cause instanceof ApiError && cause.status >= 400 && cause.status < 500
      if (rejected) {
        // The server said no: this command will never apply, so do not resend it.
        unanswered.current = null
        // Whatever the reason, show the session as the server has it now.
        await queryClient.invalidateQueries({ queryKey: ['session', current.id] })
        void queryClient.invalidateQueries({ queryKey: ['trading', current.id] })
        void queryClient.invalidateQueries({ queryKey: ['strategy', current.id] })
        void queryClient.invalidateQueries({ queryKey: ['structure', current.id] })
        for (const feed of barFeeds.values()) {
          feed.syncedTo = null
          feed.reload()
        }
      }
      setError(
        cause instanceof ApiError && cause.code === 'REVISION_CONFLICT'
          ? '這個回測已在別的視窗前進，已更新到最新位置。'
          : cause instanceof Error
            ? cause.message
            : '前進失敗。',
      )
      return false
    } finally {
      inFlight.current = false
      setBusy(false)
    }
  }, [queryClient])

  useEffect(() => {
    if (!playing) return
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const tick = async () => {
      const started = performance.now()
      const step = stepOnce()
      running.current = step
      const more = await step
      if (cancelled) return
      if (!more) {
        setPlaying(false)
        return
      }
      const interval = 1000 / latest.current.speed
      timer = setTimeout(() => void tick(), Math.max(0, interval - (performance.now() - started)))
    }
    void tick()
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [playing, stepOnce])

  return {
    playing,
    busy,
    unit,
    speed,
    error,
    canAdvance,
    setUnit: (next) => {
      savePref(UNIT_KEY, next)
      setUnit(next)
    },
    setSpeed: (next) => {
      savePref(SPEED_KEY, String(next))
      setSpeed(next)
    },
    play: () => canAdvance && setPlaying(true),
    pause: () => setPlaying(false),
    step: () => {
      if (!playing) running.current = stepOnce()
    },
    halt: async () => {
      setPlaying(false)
      await running.current.catch(() => undefined)
    },
  }
}
