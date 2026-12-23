import { expect, type Page } from '@playwright/test'
import { createSession, openWorkspace, pickTool, SHOTS, type CreatedSession } from './helpers'
import { test } from './test'

test.use({ viewport: { width: 1440, height: 900 } })

interface ApiBar {
  open_utc_ms: number
  close_utc_ms: number
  open: string
  high: string
  low: string
  close: string
}

const cursor = (page: Page) => page.getByTestId('replay-cursor')
const state = (page: Page) => page.getByTestId('replay-state')

async function serverSession(page: Page, id: string) {
  return (await (await page.request.get(`/api/v1/sessions/${id}`)).json()) as {
    cursor_utc_ms: number
    revision: number
    state: string
  }
}

/** What a chart is drawing, read from the chart itself. */
async function drawn(page: Page, chartId: 'anchor' | 'confirm') {
  return page.evaluate((id) => {
    const charts = (window as unknown as { __tactovynCharts: Map<string, { getDataList: () => Record<string, number>[] }> })
      .__tactovynCharts
    return charts
      .get(id)!
      .getDataList()
      .map((b) => [b.timestamp, b.open, b.high, b.low, b.close])
  }, chartId)
}

/** What the API says the session may see on a timeframe: every closed bar plus the forming one. */
async function served(page: Page, session: CreatedSession, timeframe: string) {
  const bars: ApiBar[] = []
  let before: number | undefined
  let partial: ApiBar | null = null
  for (;;) {
    const query = new URLSearchParams({ timeframe, limit: '2000', ...(before ? { before: String(before) } : {}) })
    const page_ = (await (await page.request.get(`/api/v1/sessions/${session.id}/bars?${query}`)).json()) as {
      bars: ApiBar[]
      has_more: boolean
      partial: ApiBar | null
    }
    if (before === undefined) partial = page_.partial
    bars.unshift(...page_.bars)
    if (!page_.has_more) break
    before = page_.bars[0]!.open_utc_ms
  }
  if (partial) bars.push(partial)
  return bars.map((b) => [b.open_utc_ms, Number(b.open), Number(b.high), Number(b.low), Number(b.close)])
}

/** The chart shows exactly the newest bars the API serves (it may not have paged older ones in). */
async function expectChartMatchesServer(page: Page, session: CreatedSession, chartId: 'anchor' | 'confirm', timeframe: string) {
  await expect(page.getByTestId(`chart-${chartId}`)).toHaveAttribute('data-status', 'ready')
  const expected = await served(page, session, timeframe)
  await expect
    .poll(async () => {
      const actual = await drawn(page, chartId)
      return JSON.stringify(actual) === JSON.stringify(expected.slice(-actual.length)) && actual.length > 0
    })
    .toBe(true)
}

test('step by step: the clock, the state and both charts follow the server', async ({ page }) => {
  const session = await openWorkspace(page)
  await expect(cursor(page)).toHaveText('2025-03-19 00:00')
  await expect(state(page)).toHaveText('尚未開始')

  await page.getByTestId('replay-step').click()
  await expect(cursor(page)).toHaveText('2025-03-19 00:01')
  await expect(state(page)).toHaveText('已暫停')
  await page.keyboard.press('ArrowRight')
  await expect(cursor(page)).toHaveText('2025-03-19 00:02')
  // Two minutes into the hour both charts end with a forming bar built from those minutes only.
  await expectChartMatchesServer(page, session, 'anchor', '1H')
  await expectChartMatchesServer(page, session, 'confirm', '30m')

  // A larger step ends on that timeframe's close, wherever it started from.
  const steps = page.getByTestId('replay-unit').locator('option')
  await expect(steps).toHaveText(['每步 1m', '每步 5m', '每步 15m', '每步 30m', '每步 1H', '每步 4H'])
  for (const [unit, time] of [['5m', '00:05'], ['15m', '00:15']] as const) {
    await page.getByTestId('replay-unit').selectOption(unit)
    await page.getByTestId('replay-step').click()
    await expect(cursor(page)).toHaveText(`2025-03-19 ${time}`)
  }
  await page.getByTestId('replay-unit').selectOption('30m')
  await page.getByTestId('replay-step').click()
  await expect(cursor(page)).toHaveText('2025-03-19 00:30')
  await page.getByTestId('replay-unit').selectOption('1H')
  await page.getByTestId('replay-step').click()
  await expect(cursor(page)).toHaveText('2025-03-19 01:00')
  await page.getByTestId('replay-step').click()
  await expect(cursor(page)).toHaveText('2025-03-19 02:00')
  await expectChartMatchesServer(page, session, 'anchor', '1H')
  await expectChartMatchesServer(page, session, 'confirm', '30m')
  await page.getByTestId('replay-unit').selectOption('4H')
  await page.getByTestId('replay-step').click()
  await expect(cursor(page)).toHaveText('2025-03-19 04:00')
  expect((await serverSession(page, session.id)).revision).toBe(8)
  await page.screenshot({ path: `${SHOTS}/../m2/replay-stepped-1440x900-dark.png` })
})

test('play, change speed and timeframes on the fly, pause: nothing is skipped or shown early', async ({ page }) => {
  const maxClose = { value: 0 }
  const leaks: string[] = []
  page.on('response', async (response) => {
    const url = response.url()
    if (!response.ok() || !(url.includes('/bars') || url.endsWith('/advance'))) return
    const body = await response.json()
    const limit = url.endsWith('/advance') ? body.to_cursor_utc_ms : body.cursor_utc_ms
    const bars: ApiBar[] = url.endsWith('/advance')
      ? Object.values(body.bars as Record<string, { closed: ApiBar[]; partial: ApiBar | null }>).flatMap((d) => [
          ...d.closed,
          ...(d.partial ? [d.partial] : []),
        ])
      : [...body.bars, ...(body.partial ? [body.partial] : [])]
    for (const bar of bars) {
      maxClose.value = Math.max(maxClose.value, bar.close_utc_ms)
      if (bar.close_utc_ms > limit) leaks.push(url)
    }
  })
  const session = await openWorkspace(page)
  await page.getByTestId('replay-speed').selectOption('10')
  await page.keyboard.press('Space')
  await expect(state(page)).toHaveText('播放中')
  await expect(page.getByTestId('replay-step')).toBeDisabled() // one driver at a time
  await expect.poll(async () => (await serverSession(page, session.id)).revision).toBeGreaterThan(8)

  // Switch what the charts show while it runs; they must still end up complete.
  await page.getByTestId('tf-anchor-5m').click()
  await page.getByTestId('replay-unit').selectOption('30m')
  await page.getByTestId('tf-confirm-4H').click()
  await expect.poll(async () => (await serverSession(page, session.id)).revision).toBeGreaterThan(30)
  await page.screenshot({ path: `${SHOTS}/../m2/replay-playing-1440x900-dark.png` })
  await page.keyboard.press('Space')
  await expect(state(page)).toHaveText('已暫停')

  // Paused means paused: the server position stops moving.
  await expect(page.getByTestId('replay-step')).toBeEnabled()
  const stopped = await serverSession(page, session.id)
  await page.waitForTimeout(700)
  expect(await serverSession(page, session.id)).toEqual(stopped)

  await expectChartMatchesServer(page, session, 'anchor', '5m')
  await expectChartMatchesServer(page, session, 'confirm', '4H')
  expect(leaks).toEqual([])
  expect(maxClose.value).toBeLessThanOrEqual(stopped.cursor_utc_ms)
  expect(maxClose.value).toBeGreaterThan(session.cursor_utc_ms) // and the replay really moved
})

test('the position survives a reload and continues from there', async ({ page }) => {
  const session = await openWorkspace(page)
  await page.getByTestId('replay-unit').selectOption('1H')
  for (const time of ['01:00', '02:00', '03:00']) {
    await page.getByTestId('replay-step').click()
    await expect(cursor(page)).toHaveText(`2025-03-19 ${time}`)
  }
  await page.reload()
  await expect(cursor(page)).toHaveText('2025-03-19 03:00')
  await expect(state(page)).toHaveText('已暫停')
  await expectChartMatchesServer(page, session, 'anchor', '1H')
  await page.getByTestId('replay-step').click() // the chosen step size is remembered
  await expect(cursor(page)).toHaveText('2025-03-19 04:00')

  // The list shows where it stands and offers to continue.
  await page.getByTestId('back-to-list').click()
  const row = page.getByTestId('session-row').first()
  await expect(row).toContainText('已暫停')
  await row.getByRole('button', { name: '繼續' }).click()
  await expect(cursor(page)).toHaveText('2025-03-19 04:00')
})

test('playing to the end date completes the session and stops', async ({ page }) => {
  const session = await openWorkspace(page, { start_date: '2025-03-31', end_date: '2025-03-31' })
  await page.getByTestId('replay-unit').selectOption('1H')
  await page.getByTestId('replay-speed').selectOption('10')
  await page.getByTestId('replay-play').click()
  await expect(state(page)).toHaveText('已完成', { timeout: 20_000 })
  await expect(cursor(page)).toHaveText('2025-04-01 00:00')
  await expect(page.getByTestId('replay-progress')).toHaveText('100%')
  await expect(page.getByTestId('replay-play')).toBeDisabled()
  await expect(page.getByTestId('replay-step')).toBeDisabled()
  expect((await serverSession(page, session.id)).state).toBe('COMPLETED')
  await expectChartMatchesServer(page, session, 'anchor', '1H')
  await page.screenshot({ path: `${SHOTS}/../m2/replay-completed-1440x900-dark.png` })
})

test('a step whose answer is lost is not applied twice when retried', async ({ page }) => {
  const session = await openWorkspace(page)
  await page.route('**/advance', async (route) => {
    await route.fetch() // the server applies it
    await route.abort() // the browser never hears back
  })
  await page.getByTestId('replay-step').click()
  await expect(page.getByTestId('replay-error')).toBeVisible()
  await expect(cursor(page)).toHaveText('2025-03-19 00:00') // the screen has not moved
  expect((await serverSession(page, session.id)).revision).toBe(1) // the server has
  await page.unroute('**/advance')

  await page.getByTestId('replay-step').click() // same command again: returns the first outcome
  await expect(cursor(page)).toHaveText('2025-03-19 00:01')
  await expect(page.getByTestId('replay-error')).toBeHidden()
  expect((await serverSession(page, session.id)).revision).toBe(1)
  await page.getByTestId('replay-step').click()
  await expect(cursor(page)).toHaveText('2025-03-19 00:02')
  await expectChartMatchesServer(page, session, 'anchor', '1H')
})

test('a window that fell behind catches up instead of stepping from a stale position', async ({ page }) => {
  const session = await openWorkspace(page)
  // Another window moves the same session three hours on.
  const other = await page.request.post(`/api/v1/sessions/${session.id}/advance`, {
    data: { command_id: crypto.randomUUID(), expected_revision: 0, unit: '1H', count: 3 },
  })
  expect(other.ok()).toBe(true)
  await page.getByTestId('replay-step').click()
  await expect(page.getByTestId('replay-error')).toContainText('已在別的視窗前進')
  await expect(cursor(page)).toHaveText('2025-03-19 03:00')
  await expectChartMatchesServer(page, session, 'anchor', '1H')
  await page.getByTestId('replay-step').click()
  await expect(cursor(page)).toHaveText('2025-03-19 03:01')
  await expect(page.getByTestId('replay-error')).toBeHidden()
})

test('space and arrow keys are left alone in form controls and dialogs', async ({ page }) => {
  const session = await openWorkspace(page)
  await page.getByTestId('replay-unit').focus()
  await page.keyboard.press('ArrowRight') // changes the select, not the clock
  // With a dialog open the keys belong to the dialog.
  await pickTool(page, 'hline')
  const box = (await page.getByTestId('chart-anchor').boundingBox())!
  await page.mouse.click(box.x + box.width * 0.5, box.y + box.height * 0.5)
  await page.getByTestId('clear-drawings').click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.keyboard.press('ArrowRight')
  await page.waitForTimeout(400)
  expect((await serverSession(page, session.id)).revision).toBe(0)
  await page.getByRole('button', { name: '取消' }).click()
  await expect(state(page)).toHaveText('尚未開始')

  // After clicking a toolbar button, Space still means play/pause.
  await page.getByTestId('toggle-london').click()
  await page.keyboard.press('Space')
  await expect(state(page)).toHaveText('播放中')
  await expect(page.getByTestId('toggle-london')).toHaveAttribute('aria-pressed', 'false') // not toggled back
  await page.keyboard.press('Space')
  await expect(state(page)).toHaveText('已暫停')
})

test('an auto session has no replay controls', async ({ page }) => {
  const session = await createSession(page, { mode: 'AUTO' })
  await page.goto(`/sessions/${session.id}`)
  await expect(page.getByTestId('auto-start')).toBeVisible()
  await expect(page.getByTestId('replay-controls')).toHaveCount(0)
})

for (const [width, height] of [
  [1280, 720],
  [1024, 768],
] as const) {
  test(`${width}x${height}: replay controls fit and work`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    await openWorkspace(page)
    for (const id of ['replay-play', 'replay-step', 'replay-unit', 'replay-speed', 'replay-cursor', 'toggle-structure']) {
      await expect(page.getByTestId(id)).toBeInViewport({ ratio: 1 })
    }
    await page.getByTestId('replay-step').click()
    await expect(cursor(page)).toHaveText('2025-03-19 00:01')
    await page.screenshot({ path: `${SHOTS}/../m2/replay-${width}x${height}-dark.png` })
  })
}
