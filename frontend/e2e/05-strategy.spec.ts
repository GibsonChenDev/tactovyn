import { expect, type Page } from '@playwright/test'
import { chartsReady, createSession, expectNoPageOverflow, expectStructure, openWorkspace, SHOTS, VIEWPORTS, type CreatedSession, type Marks } from './helpers'
import { test } from './test'

test.use({ viewport: { width: 1440, height: 900 } })

const M4 = `${SHOTS}/../m4`
const FAST = { anchor_timeframe: '15m', confirm_timeframe: '5m' }

interface ServerEvent {
  id: string
  type: string
  timeframe: string
  detected_at_utc_ms: number
  setup_id: string | null
  direction: 'LONG' | 'SHORT' | null
  swings: Record<string, { time_utc_ms: number }>
}
interface ServerStrategy {
  cursor_utc_ms: number
  warming_up: boolean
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

/** Ids of the strategy overlays a chart is drawing, read from the chart itself. */
async function drawn(page: Page, chartId: 'anchor' | 'confirm'): Promise<string[]> {
  return page.evaluate((id) => {
    const charts = (window as unknown as { __tactovynCharts: Map<string, { getOverlays: (f: { groupId: string }) => { id: string }[] }> })
      .__tactovynCharts
    return charts
      .get(id)!
      .getOverlays({ groupId: 'structure' })
      .map((overlay) => overlay.id)
      .sort()
  }, chartId)
}

/** What a chart showing `timeframe` may draw for these events. */
function expected(events: ServerEvent[], timeframe: string): Marks {
  const marks: Marks = {}
  for (const event of events) {
    const at = event.detected_at_utc_ms - 1 // inside the bar that closed then
    if (event.type === 'SIGNAL_READY') marks[`signal-${event.id}`] = [at, at]
    else if (event.timeframe !== timeframe) continue
    else if (event.type === 'SWING_CONFIRMED') marks[`swing-${event.id}`] = [event.swings.swing.time_utc_ms, event.swings.swing.time_utc_ms]
    else if (event.type === 'ANCHOR_SETUP') marks[`level-${event.id}`] = [event.swings[event.direction === 'LONG' ? 'L2' : 'H2'].time_utc_ms, at]
    else if (event.type === 'CHOCH_CONFIRMED') marks[`level-${event.id}`] = [event.swings.choch_level.time_utc_ms, at]
  }
  return marks
}

const count = (events: ServerEvent[], type: string) => events.filter((event) => event.type === type).length

test('a new session shows warm-up structure and no setups', async ({ page }) => {
  const session = await openWorkspace(page, FAST)
  const served = await strategy(page, session)
  expect(served.events.length).toBeGreaterThan(0)
  expect(served.events.every((event) => event.type === 'SWING_CONFIRMED' && event.detected_at_utc_ms <= session.cursor_utc_ms)).toBe(true)
  await expectStructure(page, 'anchor', expected(served.events, '15m'))
  await expectStructure(page, 'confirm', expected(served.events, '5m'))

  await expect(page.getByTestId('count-signals')).toHaveText('0')
  await page.getByTestId('tab-signals').click()
  await expect(page.getByTestId('strategy-status')).toContainText('主週期 15m · 次週期 5m')
  await expect(page.getByTestId('strategy-status')).toContainText('暫定規則，未校準，僅供研究')
  await expect(page.getByTestId('signals-empty')).toBeVisible()
})

test('charts and the signals table show exactly what the strategy reported up to the clock', async ({ page }) => {
  const session = await createSession(page, FAST)
  await advance(page, session, '1D', 3)
  await page.goto(`/sessions/${session.id}`)
  await chartsReady(page)

  let served = await strategy(page, session)
  expect(count(served.events, 'ANCHOR_SETUP')).toBeGreaterThan(0)
  expect(count(served.events, 'SIGNAL_READY')).toBeGreaterThan(0)
  await expectStructure(page, 'anchor', expected(served.events, '15m'))
  await expectStructure(page, 'confirm', expected(served.events, '5m'))

  await page.getByTestId('tab-signals').click()
  await expect(page.getByTestId('count-signals')).toHaveText(String(count(served.events, 'SIGNAL_READY')))
  await expect(page.getByTestId('signal-row')).toHaveCount(count(served.events, 'ANCHOR_SETUP'))
  await expect(page.locator('[data-testid=signal-row][data-outcome=SIGNAL]')).toHaveCount(count(served.events, 'SIGNAL_READY'))
  await expect(page.getByTestId('strategy-running')).toBeVisible()
  await page.waitForTimeout(350)
  await page.screenshot({ path: `${M4}/workspace-signals-1440x900-dark.png` })

  // Stepping in the page adds only what each step made known; the result equals the server's.
  const knownBefore = served.events.length
  await page.getByTestId('replay-unit').selectOption('15m')
  for (let i = 0; i < 24; i++) {
    const before = await page.getByTestId('replay-cursor').innerText()
    await page.getByTestId('replay-step').click()
    await expect(page.getByTestId('replay-cursor')).not.toHaveText(before)
  }
  served = await strategy(page, session)
  expect(served.events.length).toBeGreaterThan(knownBefore)
  await expectStructure(page, 'anchor', expected(served.events, '15m'))
  await expectStructure(page, 'confirm', expected(served.events, '5m'))
  await expect(page.getByTestId('signal-row')).toHaveCount(count(served.events, 'ANCHOR_SETUP'))
  await expect(page.getByTestId('count-signals')).toHaveText(String(count(served.events, 'SIGNAL_READY')))
  // Nothing drawn or listed is from after the clock.
  expect(served.events.every((event) => event.detected_at_utc_ms <= served.cursor_utc_ms)).toBe(true)

  // Reloading gives the same picture as stepping did.
  await page.reload()
  await chartsReady(page)
  await expectStructure(page, 'anchor', expected(served.events, '15m'))

  // Structure belongs to its timeframe: on another timeframe only the signals remain.
  await page.getByTestId('tf-anchor-1H').click()
  await expectStructure(page, 'anchor', expected(served.events, '1H'))
  await page.getByTestId('tf-anchor-15m').click()
  await expectStructure(page, 'anchor', expected(served.events, '15m'))

  // The layer can be hidden without touching anything else.
  await page.getByTestId('toggle-structure').click()
  await expect.poll(() => drawn(page, 'anchor')).toEqual([])
  await expect.poll(() => drawn(page, 'confirm')).toEqual([])
  await page.getByTestId('toggle-structure').click()
  await expectStructure(page, 'confirm', expected(served.events, '5m'))
})

test('clicking a signal brings its moment into view on both charts', async ({ page }) => {
  const session = await createSession(page, FAST)
  await advance(page, session, '1D', 3)
  await page.goto(`/sessions/${session.id}`)
  await chartsReady(page)
  const served = await strategy(page, session)
  const signal = served.events.find((event) => event.type === 'SIGNAL_READY')!
  expect(signal).toBeTruthy()

  await page.getByTestId('tab-signals').click()
  await page.locator('[data-testid=signal-row][data-outcome=SIGNAL]').last().click()
  for (const chartId of ['anchor', 'confirm'] as const) {
    await expect
      .poll(() =>
        page.evaluate(
          ([id, timestamp]) => {
            type C = { convertToPixel: (p: { timestamp: number; value: number }, f: { paneId: string }) => { x?: number }; getSize: (pane: string, position: string) => { width: number } | null; getDataList: () => { close: number }[] }
            const chart = (window as unknown as { __tactovynCharts: Map<string, C> }).__tactovynCharts.get(id as string)!
            const value = chart.getDataList().at(-1)!.close
            const x = chart.convertToPixel({ timestamp: timestamp as number, value }, { paneId: 'candle_pane' }).x ?? -1
            const width = chart.getSize('candle_pane', 'main')?.width ?? 0
            return x > 0 && x < width
          },
          [chartId, signal.detected_at_utc_ms - 1] as const,
        ),
      )
      .toBe(true)
  }
  await page.waitForTimeout(350)
  await page.screenshot({ path: `${M4}/signal-located-1440x900-dark.png` })
})

for (const [width, height] of VIEWPORTS.slice(1)) {
  test(`signals tab fits at ${width}x${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    const session = await createSession(page, FAST)
    await advance(page, session, '1D', 3)
    await page.goto(`/sessions/${session.id}`)
    await page.getByTestId('tab-signals').click()
    await expect(page.getByTestId('signals-table')).toBeVisible()
    await expectNoPageOverflow(page)
    await page.waitForTimeout(350)
    await page.screenshot({ path: `${M4}/workspace-signals-${width}x${height}-dark.png` })
  })
}
