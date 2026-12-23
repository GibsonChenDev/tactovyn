import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

type Prefs = typeof import('./prefs')

/** A fresh copy of the module, as after starting the program again. */
async function start(): Promise<Prefs> {
  vi.resetModules()
  return import('./prefs')
}

const reply = (status: number, body: unknown = {}) => new Response(JSON.stringify(body), { status })
const sent = (fetch: ReturnType<typeof vi.fn>) =>
  fetch.mock.calls.filter(([, init]) => init?.method === 'PATCH').map(([, init]) => JSON.parse(init.body as string).values)

describe('preferences', () => {
  // No localStorage here (node), which is also the desktop window's situation after a restart.
  const fetch = vi.fn()
  beforeEach(() => {
    vi.useFakeTimers()
    fetch.mockReset()
    vi.stubGlobal('fetch', fetch)
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('reads what the program kept', async () => {
    fetch.mockResolvedValue(reply(200, { values: { 'tactovyn.candles': 'mono' } }))
    const prefs = await start()
    await prefs.loadPrefs()
    expect(prefs.readPref('tactovyn.candles')).toBe('mono')
    expect(prefs.readPref('tactovyn.fib')).toBeNull()
  })

  it('sends one change at a time, and only the latest of those that piled up', async () => {
    let answer = () => {}
    fetch.mockImplementation(() => new Promise((resolve) => (answer = () => resolve(reply(200)))))
    const prefs = await start()
    prefs.savePref('tactovyn.a', '1')
    prefs.savePref('tactovyn.a', '2')
    prefs.savePref('tactovyn.a', '3')
    expect(sent(fetch)).toEqual([{ 'tactovyn.a': '1' }])
    answer()
    await vi.advanceTimersByTimeAsync(0)
    expect(sent(fetch)).toEqual([{ 'tactovyn.a': '1' }, { 'tactovyn.a': '3' }])
  })

  it('tries again when the program does not answer, without undoing a newer change', async () => {
    fetch.mockRejectedValueOnce(new Error('offline')).mockResolvedValue(reply(200))
    const prefs = await start()
    prefs.savePref('tactovyn.a', '1')
    prefs.savePref('tactovyn.b', '1')
    await vi.advanceTimersByTimeAsync(0)
    prefs.savePref('tactovyn.a', '2')
    await vi.advanceTimersByTimeAsync(5000)
    expect(sent(fetch).at(-1)).toEqual({ 'tactovyn.a': '2', 'tactovyn.b': '1' })
    expect(prefs.readPref('tactovyn.a')).toBe('2')
  })

  it('does not resend a refused value', async () => {
    fetch.mockImplementation(async () => reply(422))
    const prefs = await start()
    prefs.savePref('tactovyn.a', '1')
    await vi.advanceTimersByTimeAsync(20_000)
    expect(sent(fetch)).toHaveLength(1)
  })

  it('keeps choices for the visit on the cloud service, which stores none', async () => {
    fetch.mockImplementation(async () => reply(404))
    const prefs = await start()
    await prefs.loadPrefs()
    prefs.savePref('tactovyn.theme', 'light')
    expect(prefs.readPref('tactovyn.theme')).toBe('light')
    expect(sent(fetch)).toHaveLength(0)
  })
})
