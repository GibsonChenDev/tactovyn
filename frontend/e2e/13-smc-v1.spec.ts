import { expect, test, type Page } from '@playwright/test'
import { chartsReady, createSession, expectNoPageOverflow, SHOTS, type CreatedSession } from './helpers'

test.use({ viewport: { width: 1440, height: 900 } })

const ZIGZAG_SHOTS = `${SHOTS}/../smc_v1`
const ZIGZAG = { strategy_id: 'smc_v1', strategy_version: '0.1.0' }

interface Swing {
  kind: 'HIGH' | 'LOW'
  time_utc_ms: number
  price: string
  confirmed_at_utc_ms: number
}
interface ServerEvent {
  id: string
  type: string
  timeframe: string
  detected_at_utc_ms: number
  direction: 'LONG' | 'SHORT' | null
  swings: { swing?: Swing; previous?: Swing; level?: Swing }
  details: { label?: string | null; kind?: string }
}
interface ServerStrategy {
  cursor_utc_ms: number
  warming_up: boolean
  gives_signals: boolean
  pending_swings: { timeframe: string; kind: 'HIGH' | 'LOW'; time_utc_ms: number }[]
  timeframes: string[]
  events: ServerEvent[]
}

async function strategy(page: Page, session: CreatedSession): Promise<ServerStrategy> {
  return (await (await page.request.get(`/api/v1/sessions/${session.id}/strategy`)).json()) as ServerStrategy
}

async function advance(page: Page, session: CreatedSession, unit: string, count: number) {
  const current = (await (await page.request.get(`/api/v1/sessions/${session.id}`)).json()) as { revision: number }
  const response = await page.request.post(`/api/v1/sessions/${session.id}/advance`, {
    data: { command_id: crypto.randomUUID(), expected_revision: current.revision, unit, count, timeframes: [] },
  })
  expect(response.status()).toBe(200)
}

/** The strategy overlays a chart is drawing, read from the chart itself: id to the data it was drawn with. */
async function drawn(page: Page, chartId: 'anchor' | 'confirm'): Promise<Record<string, { label?: string; faded?: boolean }>> {
  return page.evaluate((id) => {
    const charts = (
      window as unknown as { __tactovynCharts: Map<string, { getOverlays: (f: { groupId: string }) => { id: string; extendData?: { label?: string; faded?: boolean } }[] }> }
    ).__tactovynCharts
    return Object.fromEntries(
      charts
        .get(id)!
        .getOverlays({ groupId: 'structure' })
        .map((overlay) => [overlay.id, { label: overlay.extendData?.label, faded: overlay.extendData?.faded }]),
    )
  }, chartId)
}

const of = (served: ServerStrategy, type: string, timeframe: string) =>
  served.events.filter((event) => event.type === type && event.timeframe === timeframe)
const swingsOf = (served: ServerStrategy, timeframe = '15m') => of(served, 'SWING_CONFIRMED', timeframe)
const breaksOf = (served: ServerStrategy, timeframe = '15m') => of(served, 'STRUCTURE_BREAK', timeframe)

/** What the chart should draw: a ring per final swing, a line per pair of neighbours, one
 * dashed line to the point that can still move, and a level line per break. */
function expectedIds(served: ServerStrategy, timeframe: string): string[] {
  const swings = swingsOf(served, timeframe)
  const ids = swings.map((event) => `swing-${event.id}`)
  for (const event of swings) if (event.swings.previous) ids.push(`leg-${event.id}`)
  const last = swings.at(-1)
  const pending = served.pending_swings.find((swing) => swing.timeframe === timeframe)
  if (last && pending && pending.kind !== last.swings.swing!.kind) ids.push(`leg-pending-${timeframe}`)
  for (const event of breaksOf(served, timeframe)) ids.push(`level-${event.id}`)
  return ids.sort()
}

test('an SMC_v1 backtest is created with one timeframe and nothing else to choose', async ({ page }) => {
  await page.goto('/')
  await page.getByTestId(/^(empty-)?new-backtest$/).first().click()
  const dialog = page.getByTestId('new-backtest-dialog')
  await expect(dialog).toBeVisible()
  const zigzag = await page.getByTestId('form-strategy').locator('option', { hasText: 'SMC_v1' }).getAttribute('value')
  await page.getByTestId('form-strategy').selectOption(zigzag!)
  await expect(page.getByTestId('form-confirm')).toBeHidden()
  await expect(page.getByTestId('form-anchor').locator('option')).toHaveText(['1m', '5m', '15m', '30m', '1H', '4H', '1D', '1W'])
  // It only marks structure, and the form says so.
  await expect(page.getByTestId('form-no-signals')).toBeVisible()
  await page.getByTestId('form-anchor').selectOption('15m')
  await page.waitForTimeout(200)
  await dialog.screenshot({ path: `${ZIGZAG_SHOTS}/new-backtest-smc-v1-dark.png` })
  await page.getByTestId('form-submit').click()
  await expect(page.getByTestId('workspace')).toBeVisible()
  await chartsReady(page)
  await expect(page.getByTestId('session-strategy')).toContainText('SMC_v1 v0.1.0')
  await expect(page.getByTestId('strategy-tf-anchor')).toContainText('15m')
})

test('the chart draws final swings, their labels, CHoCH and BOS exactly as far as the clock has gone', async ({ page }) => {
  const session = await createSession(page, { ...ZIGZAG, anchor_timeframe: '15m' })
  await advance(page, session, '1D', 4)
  await page.goto(`/sessions/${session.id}`)
  await chartsReady(page)

  let served = await strategy(page, session)
  expect(served.gives_signals).toBe(false)
  expect(served.warming_up).toBe(false)
  expect(served.events.every((event) => ['SWING_CONFIRMED', 'STRUCTURE_BREAK'].includes(event.type))).toBe(true)
  expect(served.timeframes).toEqual(['15m', '5m', '1H', '4H'])
  const swings = swingsOf(served)
  expect(swings.length).toBeGreaterThan(10)
  for (const [index, event] of swings.entries()) {
    // Nothing is known ahead of the clock, and a swing is final only after its own bar.
    expect(event.detected_at_utc_ms).toBeLessThanOrEqual(served.cursor_utc_ms)
    expect(event.detected_at_utc_ms).toBeGreaterThan(event.swings.swing!.time_utc_ms)
    if (index === 0) continue
    expect(event.swings.previous).toEqual(swings[index - 1].swings.swing)
    expect(event.swings.swing!.kind).not.toBe(event.swings.previous!.kind)
  }
  const breaks = breaksOf(served)
  const chochs = breaks.filter((event) => event.details.kind === 'CHOCH')
  const boses = breaks.filter((event) => event.details.kind === 'BOS')
  expect(chochs.length).toBeGreaterThan(0)
  expect(boses.length).toBeGreaterThan(0)
  expect(chochs.length + boses.length).toBe(breaks.length)
  // A change of character goes against the break before it; a break of structure goes with it.
  for (const [index, event] of breaks.entries()) {
    const before = breaks[index - 1]
    expect(event.details.kind).toBe(before && before.direction !== event.direction ? 'CHOCH' : 'BOS')
    expect(event.detected_at_utc_ms).toBeGreaterThanOrEqual(event.swings.level!.confirmed_at_utc_ms)
  }

  await expect.poll(async () => Object.keys(await drawn(page, 'anchor')).sort()).toEqual(expectedIds(served, '15m'))
  const onChart = await drawn(page, 'anchor')
  for (const event of swings) expect(onChart[`swing-${event.id}`].label).toBe(event.details.label ?? undefined)
  expect(new Set(swings.map((event) => event.details.label).filter(Boolean))).toEqual(new Set(['HH', 'HL', 'LH', 'LL']))
  // CHoCH stands out; BOS is drawn fainter.
  for (const event of chochs) expect(onChart[`level-${event.id}`]).toEqual({ label: 'CHoCH', faded: false })
  for (const event of boses) expect(onChart[`level-${event.id}`]).toEqual({ label: 'BOS', faded: true })

  await page.getByTestId('tab-signals').click()
  await expect(page.getByTestId('strategy-swing-count')).toHaveText(
    `時間框架 15m · 已定案 ${swings.length} 個波段高低點 · CHoCH ${chochs.length} 次 · BOS ${boses.length} 次`,
  )
  await expect(page.getByTestId('break-row')).toHaveCount(breaks.length)
  await expect(page.locator('[data-testid="break-row"][data-kind="CHoCH"]')).toHaveCount(chochs.length)
  const newest = breaks.at(-1)!
  await expect(page.getByTestId('break-row').first()).toHaveAttribute('data-kind', newest.details.kind === 'CHOCH' ? 'CHoCH' : 'BOS')
  await expect(page.getByTestId('count-signals')).toHaveText('0')
  await expectNoPageOverflow(page)
  await page.waitForTimeout(350)
  await page.screenshot({ path: `${ZIGZAG_SHOTS}/workspace-structure-1440x900-dark.png` })

  // Stepping bar by bar: what was reported never changes, and new things only arrive.
  const before = served
  await page.getByTestId('replay-unit').selectOption('15m')
  for (let i = 0; i < 40; i++) {
    const cursor = await page.getByTestId('replay-cursor').innerText()
    await page.getByTestId('replay-step').click()
    await expect(page.getByTestId('replay-cursor')).not.toHaveText(cursor)
  }
  served = await strategy(page, session)
  expect(served.events.slice(0, before.events.length)).toEqual(before.events)
  expect(served.events.length).toBeGreaterThan(before.events.length)
  await expect.poll(async () => Object.keys(await drawn(page, 'anchor')).sort()).toEqual(expectedIds(served, '15m'))
})

test('each timeframe shows its own structure, and the list follows the chart being looked at', async ({ page }) => {
  const session = await createSession(page, { ...ZIGZAG, anchor_timeframe: '15m' })
  await advance(page, session, '1D', 4)
  await page.goto(`/sessions/${session.id}`)
  await chartsReady(page)
  await page.getByTestId('tab-signals').click()
  const served = await strategy(page, session)
  const status = page.getByTestId('strategy-swing-count')
  for (const timeframe of ['5m', '1H', '4H', '15m']) {
    await page.getByTestId(`tf-anchor-${timeframe}`).click()
    await expect.poll(async () => Object.keys(await drawn(page, 'anchor')).sort()).toEqual(expectedIds(served, timeframe))
    expect(swingsOf(served, timeframe).length).toBeGreaterThan(0)
    await expect(status).toContainText(`時間框架 ${timeframe} · 已定案 ${swingsOf(served, timeframe).length} 個`)
    await expect(page.getByTestId('break-row')).toHaveCount(breaksOf(served, timeframe).length)
    // No bar of a timeframe is used before it closed.
    for (const event of served.events) expect(event.detected_at_utc_ms).toBeLessThanOrEqual(served.cursor_utc_ms)
    if (timeframe === '1H') await page.screenshot({ path: `${ZIGZAG_SHOTS}/workspace-other-timeframe-1440x900-dark.png` })
  }
  // The other chart keeps its own timeframe; touching a chart makes the list follow it.
  await page.getByTestId('tf-confirm-1H').click()
  await expect(status).toContainText('時間框架 1H')
  await page.getByTestId('tf-anchor-15m').click()
  await expect(status).toContainText('時間框架 15m')
  // A timeframe that is not worked out says so instead of looking empty.
  await page.getByTestId('tf-anchor-1D').click()
  await expect(page.getByTestId('signals-not-worked-out')).toContainText('1D')
  expect(await drawn(page, 'anchor')).toEqual({})
})

test('an automatic run of it finishes without placing any order', async ({ page }) => {
  const session = await createSession(page, { ...ZIGZAG, mode: 'AUTO', anchor_timeframe: '15m' })
  await page.goto(`/sessions/${session.id}`)
  await expect(page.getByTestId('workspace')).toBeVisible()
  await page.getByTestId('auto-start').click()
  await expect(page.getByTestId('auto-session-state')).toHaveText('已完成', { timeout: 60_000 })
  const served = await strategy(page, session)
  expect(breaksOf(served).length).toBeGreaterThan(0)
  expect(served.events.some((event) => event.type === 'SIGNAL_READY')).toBe(false)
})
