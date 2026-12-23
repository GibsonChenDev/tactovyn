/**
 * The user's viewing preferences, kept between launches.
 *
 * The desktop window forgets its browser storage when it closes, so the desktop program keeps
 * them in its data folder. They are fetched once, before the application starts, which lets
 * every store read its saved value while it is being created. The browser's own storage holds a
 * copy; the cloud service keeps no preferences, so there it is the only one.
 */
const URL = '/api/v1/preferences'
/** Starting with default colours is better than not starting. */
const LOAD_TIMEOUT_MS = 3000
const RETRY_MS = 3000

const values = new Map<string, string>()
/** Changes the program has not confirmed yet. */
const unsent = new Map<string, string>()
let keptByProgram = true
let sending = false

export function readPref(key: string): string | null {
  const value = values.get(key)
  if (value !== undefined) return value
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

export function savePref(key: string, value: string): void {
  if (readPref(key) === value) return
  keep(key, value)
  if (!keptByProgram) return
  unsent.set(key, value)
  void flush()
}

function keep(key: string, value: string): void {
  values.set(key, value)
  try {
    localStorage.setItem(key, value)
  } catch {
    // Storage unavailable: the choice still applies for this visit.
  }
}

/** One request at a time. Dragging through colours sends the latest, not every one on the way. */
async function flush(): Promise<void> {
  if (sending) return
  sending = true
  while (unsent.size) {
    const batch = Object.fromEntries(unsent)
    unsent.clear()
    let delivered = false
    try {
      const response = await fetch(URL, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ values: batch }),
        // Reaches the program even when the window is closed right after the change.
        keepalive: true,
      })
      // A refused value would be refused again; only a missing or failing answer is retried.
      delivered = response.status < 500
    } catch {
      // The program did not answer.
    }
    if (!delivered) {
      for (const [key, value] of Object.entries(batch)) if (!unsent.has(key)) unsent.set(key, value)
      await new Promise((resolve) => setTimeout(resolve, RETRY_MS))
    }
  }
  sending = false
}

/** Call once, before anything reads a preference. Never fails: without an answer, defaults apply. */
export async function loadPrefs(): Promise<void> {
  try {
    const response = await fetch(URL, { signal: AbortSignal.timeout(LOAD_TIMEOUT_MS) })
    if (response.status === 404) keptByProgram = false
    if (!response.ok) return
    const saved = ((await response.json()) as { values: Record<string, string> }).values
    for (const [key, value] of Object.entries(saved)) keep(key, value)
  } catch {
    // The application reports an unreachable program itself.
  }
}
