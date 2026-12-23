import { useEffect, useRef, useState } from 'react'
import { useDrawings, type Drawing } from '@/features/chart/drawings'
import { currentPath } from '@/features/chart/openPaths'
import { api } from '@/shared/api/client'

export type SaveState = 'loading' | 'saved' | 'saving' | 'save-error' | 'load-error'

const SAVE_DELAY_MS = 600

/**
 * Loads a session's drawings into the drawing store and writes changes back.
 *
 * Nothing is saved until the load has succeeded, so a failed load can never overwrite the
 * stored drawings with an empty list. Saves are serialised: a change made while a save is
 * in flight is written by the next one. `retry` re-sends a failed save, or reloads after a
 * failed load. The caller mounts one instance per session (keyed), so state starts fresh.
 */
export function useDrawingPersistence(sessionId: string): { state: SaveState; retry: () => void } {
  const [state, setState] = useState<SaveState>('loading')
  const [loadAttempt, setLoadAttempt] = useState(0)
  const retrySave = useRef<() => void>(() => {})

  useEffect(() => {
    let active = true
    let loaded = false
    /** This session's drawings as last seen; frozen once the effect is cleaned up. */
    let latest: Drawing[] = []
    let saved = ''
    let saving = false
    let timer: ReturnType<typeof setTimeout> | undefined
    let unsubscribe = () => {}

    const pending = () => loaded && JSON.stringify(latest) !== saved

    const save = async (): Promise<void> => {
      if (saving || !pending()) return
      saving = true
      if (active) setState('saving')
      const sending = latest
      try {
        await api.saveDrawings(sessionId, sending)
        saved = JSON.stringify(sending)
        saving = false
        if (pending()) return save()
        if (active) setState('saved')
      } catch {
        saving = false
        if (active) setState('save-error')
      }
    }
    retrySave.current = () => void save()

    useDrawings.getState().load([])
    api
      .drawings(sessionId)
      .then(({ drawings }) => {
        if (!active) return
        latest = drawings as Drawing[]
        saved = JSON.stringify(latest)
        loaded = true
        useDrawings.getState().load(latest)
        setState('saved')
        unsubscribe = useDrawings.subscribe((next, previous) => {
          if (next.drawings === previous.drawings) return
          latest = next.drawings
          clearTimeout(timer)
          if (!pending()) return
          setState('saving') // never show "saved" while an edit is waiting to be written
          timer = setTimeout(() => void save(), SAVE_DELAY_MS)
        })
      })
      .catch(() => {
        if (active) setState('load-error')
      })

    return () => {
      active = false
      currentPath()?.finish() // a line still being clicked out is kept as far as it went
      unsubscribe()
      clearTimeout(timer)
      void save() // leaving within the debounce window must not lose the last edit
      useDrawings.getState().load([])
    }
  }, [sessionId, loadAttempt])

  return {
    state,
    retry: () => {
      if (state === 'load-error') {
        setState('loading')
        setLoadAttempt((n) => n + 1)
      } else retrySave.current()
    },
  }
}
