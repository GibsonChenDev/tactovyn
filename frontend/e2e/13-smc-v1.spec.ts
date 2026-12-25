import { expect, type Page } from '@playwright/test'
import { chartsReady, createSession, expectNoPageOverflow, expectStructure, SHOTS, type CreatedSession, type Marks } from './helpers'
import { test } from './test'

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
  swings: { swing?: Swing; previous?: Swing; level?: Swing; inducement?: Swing; start?: Swing }
  levels: Record<string, string>
  reason_code: string
  details: { began_at_utc_ms?: number; label?: string | null; name?: string; kind?: string; past_start?: boolean; inducement?: string; broke_at_utc_ms?: number }
}
interface ServerStrategy {
  cursor_utc_ms: number
  warming_up: boolean
  gives_signals: boolean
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
async function drawn(page: Page, chartId: 'anchor' | 'confirm'): Promise<Record<string, { label?: string; faded?: boolean; failed?: boolean }>> {
  return page.evaluate((id) => {
    const charts = (
      window as unknown as { __tactovynCharts: Map<string, { getOverlays: (f: { groupId: string }) => { id: string; extendData?: { label?: string; faded?: boolean; failed?: boolean } }[] }> }
    ).__tactovynCharts
    return Object.fromEntries(
      charts
        .get(id)!
        .getOverlays({ groupId: 'structure' })
        .map((overlay) => [overlay.id, { label: overlay.extendData?.label, faded: overlay.extendData?.faded, failed: overlay.extendData?.failed }]),
    )
  }, chartId)
}

const DATA_START = Date.UTC(2025, 2, 1)
const MINUTES: Record<string, number> = { '1m': 1, '5m': 5, '15m': 15, '30m': 30, '1H': 60, '4H': 240, '1D': 1440, '1W': 10080 }

/** All of the structure on one timeframe up to the clock, asked for in stretches the server allows. */
async function structure(page: Page, session: CreatedSession, timeframe: string): Promise<Served> {
  const { cursor_utc_ms: cursor } = (await (await page.request.get(`/api/v1/sessions/${session.id}`)).json()) as CreatedSession
  const whole: Served = { events: [] }
  const longest = 16_000 * MINUTES[timeframe] * 60_000
  for (let after = DATA_START; after < cursor; after += longest) {
    const params = { timeframe, after, by: Math.min(after + longest, cursor) }
    const response = await page.request.get(`/api/v1/sessions/${session.id}/structure`, { params })
    expect(response.status()).toBe(200)
    const part = (await response.json()) as Served
    whole.events.push(...part.events)
  }
  return whole
}

/** The bars on screen and all bars loaded, UTC ms. */
async function shown(page: Page, chartId: 'anchor' | 'confirm') {
  return page.evaluate((id) => {
    interface C {
      getVisibleRange: () => { from: number; to: number }
      getDataList: () => { timestamp: number; close: number }[]
    }
    const chart = (window as unknown as { __tactovynCharts: Map<string, C> }).__tactovynCharts.get(id)!
    const bars = chart.getDataList()
    const { from, to } = chart.getVisibleRange()
    return { first: bars[from].timestamp, last: bars[Math.min(to, bars.length) - 1].timestamp, bars: bars.map((bar) => bar.timestamp), close: bars.at(-1)!.close }
  }, chartId)
}

type Served = Pick<ServerStrategy, 'events'>

/** When the bar that went through a level closed; a sweep is known only later. */
const KIND_LABEL: Record<string, string> = { CHOCH: 'CHoCH', BOS: 'BOS', INVALID_BOS: 'INVALID BOS', LIQ_SWEEP: 'Liq Sweep' }
const brokeAt = (event: ServerEvent) => event.details.broke_at_utc_ms ?? event.detected_at_utc_ms

const of = (served: Served, type: string, timeframe: string) =>
  served.events.filter((event) => event.type === type && event.timeframe === timeframe)
const swingsOf = (served: Served, timeframe = '15m') => of(served, 'SWING_CONFIRMED', timeframe)
const breaksOf = (served: Served, timeframe = '15m') => of(served, 'STRUCTURE_BREAK', timeframe)
const blocksOf = (served: Served, timeframe = '15m') => of(served, 'ORDER_BLOCK', timeframe)
const blockEndsOf = (served: Served, timeframe = '15m') => of(served, 'ORDER_BLOCK_ENDED', timeframe)
/** What a block is called on the chart. */
const zoneOf = (event: ServerEvent) => `zone-${event.timeframe}-${event.swings.inducement!.kind}-${event.details.began_at_utc_ms ?? event.detected_at_utc_ms}`

/** What the chart may draw: a ring per final swing, one where a sweep ended if the swing
 * there is not final yet, a level line per break, and a box per order block. The swings are not joined with lines
 * (`JOIN_SWINGS` in structureLayer.ts). */
function expected(served: Served, timeframe: string): Marks {
  const marks: Marks = {}
  // A NEW TREND point that was an ordinary swing before is drawn once.
  const starts = new Set(swingsOf(served, timeframe).filter((event) => event.details.name).map((event) => event.swings.swing!.time_utc_ms))
  for (const event of swingsOf(served, timeframe)) {
    if (!event.details.name && starts.has(event.swings.swing!.time_utc_ms)) continue
    const at = event.swings.swing!.time_utc_ms
    marks[`swing-${event.id}`] = [at, at]
  }
  const ends = new Set(swingsOf(served, timeframe).map((event) => event.swings.swing!.time_utc_ms))
  for (const event of breaksOf(served, timeframe)) {
    const end = event.swings.inducement?.time_utc_ms
    if (end !== undefined && !ends.has(end)) marks[`inducement-${event.id}`] = [end, end]
  }
  for (const event of breaksOf(served, timeframe)) marks[`level-${event.id}`] = [event.swings.level!.time_utc_ms, brokeAt(event) - 1]
  for (const event of blocksOf(served, timeframe)) marks[zoneOf(event)] = [event.swings.start!.time_utc_ms, Number.MAX_SAFE_INTEGER]
  for (const event of blockEndsOf(served, timeframe)) marks[zoneOf(event)] = [event.swings.start!.time_utc_ms, event.detected_at_utc_ms - 1]
  return marks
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

test('the chart draws final swings, their labels, CHoCH, BOS and liquidity sweeps exactly as far as the clock has gone', async ({ page }) => {
  const session = await createSession(page, { ...ZIGZAG, anchor_timeframe: '15m' })
  await advance(page, session, '1D', 6)
  await page.goto(`/sessions/${session.id}`)
  await chartsReady(page)

  let served = await strategy(page, session)
  expect(served.gives_signals).toBe(false)
  expect(served.warming_up).toBe(false)
  expect(served.events.every((event) => ['SWING_CONFIRMED', 'STRUCTURE_BREAK', 'ORDER_BLOCK', 'ORDER_BLOCK_ENDED'].includes(event.type))).toBe(true)
  expect(served.timeframes).toEqual(['15m'])
  const swings = swingsOf(served)
  expect(swings.length).toBeGreaterThan(10)
  for (const [index, event] of swings.entries()) {
    // Nothing is known ahead of the clock, and a swing is final only after its own bar.
    expect(event.detected_at_utc_ms).toBeLessThanOrEqual(served.cursor_utc_ms)
    expect(event.detected_at_utc_ms).toBeGreaterThan(event.swings.swing!.time_utc_ms)
    if (index === 0) continue
    // The one before it on the chart, of either kind, as inner swings are left out. NEW TREND
    // can go back to a point from before the one reported last.
    const last = (['HIGH', 'LOW'] as const).map((kind) => swings.slice(0, index).findLast((s) => s.swings.swing!.kind === kind)?.swings.swing)
    const earlier = last.filter((s) => s !== undefined && s.time_utc_ms < event.swings.swing!.time_utc_ms)
    expect(event.swings.previous).toEqual(earlier.sort((a, b) => a!.time_utc_ms - b!.time_utc_ms).at(-1))
  }
  // Every change of character comes with the point the new trend starts from.
  const starts = swings.filter((event) => event.details.name === 'NEW TREND')
  const breaks = breaksOf(served)
  const chochs = breaks.filter((event) => event.details.kind === 'CHOCH')
  const boses = breaks.filter((event) => event.details.kind === 'BOS')
  const invalid = breaks.filter((event) => event.details.kind === 'INVALID_BOS')
  const sweeps = breaks.filter((event) => event.details.kind === 'LIQ_SWEEP')
  expect(chochs.length).toBeGreaterThan(0)
  expect(boses.length).toBeGreaterThan(0)
  expect(sweeps.length).toBeGreaterThan(0)
  expect(invalid.length).toBeGreaterThan(0)
  expect(chochs.length + boses.length + invalid.length + sweeps.length).toBe(breaks.length)
  // With the trend: a break of structure. Against it: a change of character, which turns it, and
  // after that the new trend goes on, or price goes beyond the end of the old one: that has gone on.
  expect(starts.map((event) => event.detected_at_utc_ms)).toEqual(chochs.map((event) => event.detected_at_utc_ms))
  let trend: string | null = null
  let turned = false
  for (const event of breaks) {
    expect(event.detected_at_utc_ms).toBeGreaterThanOrEqual(event.swings.level!.confirmed_at_utc_ms)
    if (event.details.kind === 'LIQ_SWEEP') {
      // Known only after the level was gone through, together with where the move ended.
      expect(event.swings.inducement).toBeTruthy()
      expect(event.detected_at_utc_ms).toBeGreaterThan(Number(event.details.broke_at_utc_ms))
      // On the very bar of the break of structure that took the trend on.
      expect(boses.some((bos) => bos.detected_at_utc_ms === event.detected_at_utc_ms && bos.direction !== event.direction)).toBe(true)
      continue
    }
    expect(event.swings.inducement).toBeUndefined()
    if (event.details.kind === 'INVALID_BOS') {
      // Its bar closed back at the level or short of it, and a later one settled it. The trend stays.
      const [close, level] = [Number(event.levels.close), Number(event.levels.level)]
      expect(event.direction === 'LONG' ? close <= level : close >= level).toBe(true)
      expect(event.detected_at_utc_ms).toBeGreaterThanOrEqual(brokeAt(event))
      continue
    }
    const against = trend !== null && trend !== event.direction
    expect(event.details.kind).toBe(against && !turned ? 'CHOCH' : 'BOS')
    if (event.details.kind === 'BOS') expect(event.details.past_start).toBe(against)
    trend = event.direction ?? null
    turned = event.details.kind === 'CHOCH'
  }

  // Every inducement brings its order block, on that same bar, and at most one stands at a time.
  const blocks = blocksOf(served)
  const blockEnds = blockEndsOf(served)
  expect(blocks.map((event) => [event.detected_at_utc_ms, event.swings.inducement])).toEqual(sweeps.map((event) => [event.detected_at_utc_ms, event.swings.inducement]))
  expect(blockEnds.length).toBeGreaterThanOrEqual(blocks.length - 1)
  for (const event of blocks) {
    const [edge, middle, start] = [event.levels.edge, event.levels.middle, event.swings.start!.price].map(Number) as [number, number, number]
    expect(Math.abs((edge + start) / 2 - middle)).toBeLessThan(1e-4)
    expect(edge > middle).toBe(event.direction === 'SHORT')
  }

  await expectStructure(page, 'anchor', expected(served, '15m'))
  // From far enough out all of it is on screen.
  const zoom = (space: number) =>
    page.evaluate((to) => {
      interface C {
        getBarSpace: () => { bar: number }
        setBarSpace: (space: number) => void
      }
      const chart = (window as unknown as { __tactovynCharts: Map<string, C> }).__tactovynCharts.get('anchor')!
      const was = chart.getBarSpace().bar
      chart.setBarSpace(to)
      return was
    }, space)
  const normal = await zoom(1)
  await expect.poll(async () => Object.keys(await drawn(page, 'anchor')).sort()).toEqual(Object.keys(expected(served, '15m')).sort())
  const onChart = await drawn(page, 'anchor')
  // Each sweep on the chart comes with the swing it ended at, named IDM.
  const nameOf = (swing: Swing, label: unknown) =>
    sweeps.find((event) => event.swings.inducement!.time_utc_ms === swing.time_utc_ms)?.details.inducement ?? label ?? undefined
  // One that NEW TREND came back to is drawn once, by that name.
  const startAt = new Set(starts.map((event) => event.swings.swing!.time_utc_ms))
  const drawnSwings = swings.filter((event) => event.details.name || !startAt.has(event.swings.swing!.time_utc_ms))
  expect(drawnSwings.length).toBeLessThan(swings.length)
  for (const event of drawnSwings) expect(onChart[`swing-${event.id}`].label).toBe(event.details.name ?? nameOf(event.swings.swing!, event.details.label))
  expect(new Set(Object.entries(onChart).filter(([id, mark]) => id.startsWith('swing-') && mark.label).map(([, mark]) => mark.label))).toEqual(new Set(['HH', 'HL', 'LH', 'LL', 'IDM H', 'IDM L', 'NEW TREND']))
  // CHoCH and Liq Sweep stand out; BOS is drawn fainter.
  for (const event of chochs) expect(onChart[`level-${event.id}`]).toEqual({ label: 'CHoCH', faded: false })
  for (const event of sweeps) expect(onChart[`level-${event.id}`]).toEqual({ label: 'Liq Sweep', faded: false })
  for (const event of boses) expect(onChart[`level-${event.id}`]).toEqual({ label: 'BOS', faded: true })
  for (const event of invalid) expect(onChart[`level-${event.id}`]).toEqual({ label: 'INVALID BOS', faded: false, failed: true })
  // An order block that ended stays, fainter.
  const over = new Set(blockEnds.map(zoneOf))
  expect(over.size).toBeGreaterThan(0)
  for (const event of blocks) expect(onChart[zoneOf(event)]).toEqual({ label: 'OB', faded: over.has(zoneOf(event)) })

  await page.getByTestId('tab-signals').click()
  await expect(page.getByTestId('strategy-swing-count')).toHaveText(
    `時間框架 15m · 已定案 ${swings.length} 個波段高低點 · CHoCH ${chochs.length} 次 · BOS ${boses.length} 次 · INVALID BOS ${invalid.length} 次 · Liq Sweep ${sweeps.length} 次`,
  )
  await expect(page.getByTestId('break-row')).toHaveCount(breaks.length)
  await expect(page.locator('[data-testid="break-row"][data-kind="CHoCH"]')).toHaveCount(chochs.length)
  await expect(page.locator('[data-testid="break-row"][data-kind="INVALID BOS"]')).toHaveCount(invalid.length)
  await expect(page.locator('[data-testid="break-row"][data-kind="Liq Sweep"]')).toHaveCount(sweeps.length)
  const newest = [...breaks].sort((a, b) => brokeAt(a) - brokeAt(b)).at(-1)!
  await expect(page.getByTestId('break-row').first()).toHaveAttribute('data-kind', KIND_LABEL[String(newest.details.kind)]!)
  await expect(page.getByTestId('count-signals')).toHaveText('0')
  await expectNoPageOverflow(page)
  await zoom(normal)
  await expectStructure(page, 'anchor', expected(served, '15m'))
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
  await expectStructure(page, 'anchor', expected(served, '15m'))
})

test('every timeframe shows its own structure, and the list follows the chart being looked at', async ({ page }) => {
  const session = await createSession(page, { ...ZIGZAG, anchor_timeframe: '15m' })
  await advance(page, session, '1D', 4)
  await page.goto(`/sessions/${session.id}`)
  await chartsReady(page)
  await page.getByTestId('tab-signals').click()
  const { cursor_utc_ms: cursor } = await strategy(page, session)
  const status = page.getByTestId('strategy-swing-count')
  const older = page.getByTestId('breaks-older')
  for (const timeframe of ['1m', '5m', '30m', '1H', '4H']) {
    await page.getByTestId(`tf-anchor-${timeframe}`).click()
    const served = await structure(page, session, timeframe)
    expect(swingsOf(served, timeframe).length).toBeGreaterThan(0)
    // No bar of a timeframe is used before it closed.
    for (const event of served.events) expect(event.detected_at_utc_ms).toBeLessThanOrEqual(cursor)
    await expectStructure(page, 'anchor', expected(served, timeframe))
    if (timeframe === '1H') await page.screenshot({ path: `${ZIGZAG_SHOTS}/workspace-other-timeframe-1440x900-dark.png` })
    // The list starts with the newest and goes back to the first bar when asked to.
    await expect(status).toContainText(`時間框架 ${timeframe} · `)
    const newest = breaksOf(served, timeframe).sort((a, b) => brokeAt(a) - brokeAt(b)).at(-1)!
    await expect(page.getByTestId('break-row').first()).toHaveAttribute('data-kind', KIND_LABEL[String(newest.details.kind)]!)
    await expect(async () => {
      if (await older.isEnabled({ timeout: 200 }).catch(() => false)) await older.click()
      await expect(older).toHaveCount(0, { timeout: 200 })
    }).toPass()
    await expect(page.getByTestId('break-row')).toHaveCount(breaksOf(served, timeframe).length)
    await expect(status).toContainText(`時間框架 ${timeframe} · 已定案 ${swingsOf(served, timeframe).length} 個`)
  }
  // Too few bars for a swing says so instead of looking empty.
  await page.getByTestId('tf-anchor-1W').click()
  await expect(page.getByTestId('signals-empty')).toContainText('1W 的 K 線還不夠多')
  expect(Object.keys(await drawn(page, 'anchor'))).toEqual([])
  // The other chart keeps its own timeframe; touching a chart makes the list follow it.
  await page.getByTestId('tf-confirm-1H').click()
  await expect(status).toContainText('時間框架 1H')
  await page.getByTestId('tf-anchor-15m').click()
  await expect(status).toContainText('時間框架 15m')

  // Stepping carries the timeframes on screen along, without asking for them again.
  await page.getByTestId('tf-anchor-1m').click()
  await expectStructure(page, 'anchor', expected(await structure(page, session, '1m'), '1m'))
  await expectStructure(page, 'confirm', expected(await structure(page, session, '1H'), '1H'))
  const asked: string[] = []
  page.on('request', (request) => {
    if (request.url().includes('/structure?')) asked.push(request.url())
  })
  await page.getByTestId('replay-unit').selectOption('15m')
  for (let i = 0; i < 12; i++) {
    const before = await page.getByTestId('replay-cursor').innerText()
    await page.getByTestId('replay-step').click()
    await expect(page.getByTestId('replay-cursor')).not.toHaveText(before)
  }
  // At most the start of a new stretch of 1m.
  expect(asked.length).toBeLessThanOrEqual(2)
  await expectStructure(page, 'anchor', expected(await structure(page, session, '1m'), '1m'))
  await expectStructure(page, 'confirm', expected(await structure(page, session, '1H'), '1H'))
})

test('a row from long ago brings its moment and its structure onto the charts', async ({ page }) => {
  const session = await createSession(page, { ...ZIGZAG, anchor_timeframe: '15m' })
  await advance(page, session, '1D', 6)
  await page.goto(`/sessions/${session.id}`)
  await chartsReady(page)
  await page.getByTestId('tf-anchor-1m').click()
  await expectStructure(page, 'anchor', expected(await structure(page, session, '1m'), '1m'))
  await page.getByTestId('tab-signals').click()
  // The oldest one listed for 15m: days before the 800 bars of 1m the left chart has.
  await page.getByTestId('tf-confirm-15m').click()
  const served = await strategy(page, session)
  await expect(page.getByTestId('break-row')).toHaveCount(breaksOf(served).length)
  const oldest = [...breaksOf(served)].sort((a, b) => brokeAt(a) - brokeAt(b))[0]
  const at = brokeAt(oldest) - 1
  expect((await shown(page, 'anchor')).bars[0]).toBeGreaterThan(at)
  await page.getByTestId('break-row').last().click()
  for (const [chartId, timeframe] of [['anchor', '1m'], ['confirm', '15m']] as const) {
    await expect
      .poll(async () => {
        const { first, last } = await shown(page, chartId)
        return first <= at && at < last + MINUTES[timeframe] * 60_000
      })
      .toBe(true)
    await expectStructure(page, chartId, expected(timeframe === '15m' ? served : await structure(page, session, timeframe), timeframe))
  }
  await page.waitForTimeout(350)
  await page.screenshot({ path: `${ZIGZAG_SHOTS}/old-row-located-1440x900-dark.png` })

  // The replay goes on without disturbing the old stretch, and the newest bars are one click away.
  const old = await shown(page, 'anchor')
  await page.getByTestId('replay-unit').selectOption('15m')
  for (let i = 0; i < 3; i++) {
    const before = await page.getByTestId('replay-cursor').innerText()
    await page.getByTestId('replay-step').click()
    await expect(page.getByTestId('replay-cursor')).not.toHaveText(before)
  }
  const still = await shown(page, 'anchor')
  expect([still.first, still.last]).toEqual([old.first, old.last])
  // The last bar of an old stretch is not the current price, whatever the colours.
  const priceLine = () =>
    page.evaluate(() => {
      interface C {
        getStyles: () => { candle: { priceMark: { last: { show: boolean } } } }
      }
      const chart = (window as unknown as { __tactovynCharts: Map<string, C> }).__tactovynCharts.get('anchor')!
      return chart.getStyles().candle.priceMark.last.show
    })
  expect(await priceLine()).toBe(false)
  await page.getByText('黑白', { exact: true }).click()
  await expect.poll(priceLine).toBe(false)
  await page.getByTestId('pane-anchor').getByLabel('回到最新 K 線').click()
  const latest = (await (await page.request.get(`/api/v1/sessions/${session.id}/bars?timeframe=1m&limit=800`)).json()) as { bars: { open_utc_ms: number; close: string }[] }
  await expect.poll(priceLine).toBe(true)
  await expect.poll(async () => (await shown(page, 'anchor')).bars).toEqual(latest.bars.map((bar) => bar.open_utc_ms))
  await expectStructure(page, 'anchor', expected(await structure(page, session, '1m'), '1m'))
})

test('marks are shown and hidden by group and one by one, during the replay, and it is remembered', async ({ page, browser }) => {
  const session = await createSession(page, { ...ZIGZAG, anchor_timeframe: '15m' })
  await advance(page, session, '1D', 6)
  await page.goto(`/sessions/${session.id}`)
  await chartsReady(page)
  await expect(page.getByTestId('toggle-structure')).toHaveCount(0)
  /** The names on a chart, most of the structure being on screen. */
  const names = async (on: Page = page, chartId: 'anchor' | 'confirm' = 'anchor') =>
    [...new Set(Object.values(await drawn(on, chartId)).map((mark) => mark.label ?? '-'))].filter((name) => name !== '-').sort()
  const zoomOut = (on: Page = page) =>
    on.evaluate(() => {
      const charts = (window as unknown as { __tactovynCharts: Map<string, { setBarSpace: (space: number) => void }> }).__tactovynCharts
      for (const chart of charts.values()) chart.setBarSpace(1)
    })
  const SWINGS = ['HH', 'HL', 'LH', 'LL']
  const BREAKS = ['BOS', 'CHoCH', 'IDM H', 'IDM L', 'INVALID BOS', 'Liq Sweep', 'NEW TREND']
  await zoomOut()
  await expect.poll(() => names()).toEqual([...SWINGS, ...BREAKS, 'OB'].sort())
  const everything = await drawn(page, 'anchor')

  // One click per group, on both charts, while the replay is running.
  await page.getByTestId('replay-play').click()
  await page.getByTestId('marks-swings').click()
  await expect(page.getByTestId('marks-swings')).toHaveAttribute('aria-pressed', 'false')
  await expect.poll(() => names()).toEqual([...BREAKS, 'OB'].sort())
  await expect.poll(() => names(page, 'confirm')).toEqual([...BREAKS, 'OB'].sort())
  // Order blocks have a switch of their own.
  await page.getByTestId('marks-blocks').click()
  await expect(page.getByTestId('marks-blocks')).toHaveAttribute('aria-pressed', 'false')
  await expect.poll(() => names()).toEqual(BREAKS)
  await expect.poll(() => names(page, 'confirm')).toEqual(BREAKS)
  await page.getByTestId('marks-breaks').click()
  await expect.poll(async () => Object.keys(await drawn(page, 'anchor'))).toEqual([])
  await page.getByTestId('marks-swings').click()
  // The points a sweep ended at keep their ordinary names.
  await expect.poll(() => names()).toEqual(SWINGS)
  await page.getByTestId('marks-breaks').click()
  await expect.poll(() => names()).toEqual([...SWINGS, ...BREAKS].sort())
  await page.getByTestId('marks-blocks').click()
  await expect.poll(() => names()).toEqual([...SWINGS, ...BREAKS, 'OB'].sort())
  await page.getByTestId('replay-pause').click()
  await zoomOut()
  await expect.poll(async () => Object.keys(await drawn(page, 'anchor'))).toEqual(expect.arrayContaining(Object.keys(everything)))

  // Single marks, from the menu.
  await page.getByTestId('tab-signals').click()
  const rows = await page.getByTestId('break-row').count()
  await page.getByTestId('marks-menu').click()
  await page.getByTestId('mark-BOS').click()
  await page.getByTestId('mark-HL').click()
  await page.getByTestId('mark-LH').click()
  await expect.poll(() => names()).toEqual(['HH', 'LL', 'CHoCH', 'IDM H', 'IDM L', 'INVALID BOS', 'Liq Sweep', 'NEW TREND', 'OB'].sort())
  await page.waitForTimeout(350)
  await page.screenshot({ path: `${ZIGZAG_SHOTS}/marks-menu-1440x900-dark.png` })
  // The list is a record of what happened: it keeps every row.
  expect(await page.getByTestId('break-row').count()).toBe(rows)
  await page.keyboard.press('Escape')
  await page.getByTestId('marks-breaks').click()
  await expect.poll(() => names()).toEqual(['HH', 'LL', 'OB'])
  await page.getByTestId('marks-blocks').click()
  await expect.poll(() => names()).toEqual(['HH', 'LL'])
  await page.getByTestId('marks-menu').click()
  await expect(page.getByTestId('mark-CHOCH')).toBeDisabled()
  await expect(page.getByTestId('mark-HL')).toBeEnabled()
  await page.keyboard.press('Escape')
  await page.context().close()

  // Closed and opened: the same choice, and the group comes back as it was.
  const again = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage()
  await again.goto(`/sessions/${session.id}`)
  await chartsReady(again)
  await zoomOut(again)
  await expect.poll(() => names(again)).toEqual(['HH', 'LL'])
  await again.getByTestId('marks-breaks').click()
  await expect.poll(() => names(again)).toEqual(['HH', 'LL', 'CHoCH', 'IDM H', 'IDM L', 'INVALID BOS', 'Liq Sweep', 'NEW TREND'].sort())
  await again.context().close()
})

test('the switches fit on the toolbar of a small window', async ({ page }) => {
  const session = await createSession(page, { ...ZIGZAG, anchor_timeframe: '15m' })
  for (const [width, height] of [[1280, 720], [1024, 768]] as const) {
    await page.setViewportSize({ width, height })
    await page.goto(`/sessions/${session.id}`)
    await chartsReady(page)
    const ticket = (await page.getByTestId('toggle-ticket').boundingBox())!
    expect(ticket.x + ticket.width).toBeLessThanOrEqual(width)
    // Room for the menu only: it has the switches of the groups too.
    await expect(page.getByTestId('marks-swings')).toBeHidden()
    const menu = page.getByTestId('marks-menu')
    const box = (await menu.boundingBox())!
    expect(box.x + box.width).toBeLessThanOrEqual(ticket.x)
    await menu.click()
    await page.getByTestId('marks-panel-swings').click()
    await expect(page.getByTestId('mark-HH')).toBeDisabled()
    await expect(page.getByTestId('mark-BOS')).toBeEnabled()
    await page.screenshot({ path: `${ZIGZAG_SHOTS}/marks-menu-${width}x${height}-dark.png` })
    await page.getByTestId('marks-panel-swings').click()
    await expect(page.getByTestId('mark-HH')).toBeEnabled()
    await page.keyboard.press('Escape')
    await expectNoPageOverflow(page)
  }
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
