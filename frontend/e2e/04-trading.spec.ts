import { expect, type Page } from '@playwright/test'
import { createSession, expectNoPageOverflow, openWorkspace, SHOTS, VIEWPORTS, type CreatedSession } from './helpers'
import { test } from './test'

test.use({ viewport: { width: 1440, height: 900 } })

const M3 = `${SHOTS}/../m3`

interface ServerTrading {
  session: { revision: number; state: string; cursor_utc_ms: number }
  trading: {
    quote: { bid: string; ask: string; ts_utc_ms: number }
    account: { balance: string; equity: string; used_margin: string; free_margin: string; open_risk: string }
    orders: { id: number; state: string; type: string; lots: string; reason: string | null }[]
    trades: { id: number; state: string; entry_price: string; exit_price: string | null; exit_reason: string | null; pnl: string | null; unrealized_pnl: string | null; lots: string }[]
  }
}

async function server(page: Page, session: CreatedSession): Promise<ServerTrading> {
  return (await (await page.request.get(`/api/v1/sessions/${session.id}/trading`)).json()) as ServerTrading
}

const money = (value: string) => Number(value).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const shift = (price: string, points: number) => (Number(price) + points / 100000).toFixed(5)

/** Fill the ticket for a buy with the stop and target this many points from the Ask. */
async function fillBuy(page: Page, ask: string, stop: number, target: number) {
  await page.getByTestId('sl-price').fill(shift(ask, -stop))
  await page.getByTestId('tp-price').fill(shift(ask, target))
  await expect(page.getByTestId('ticket-summary')).toHaveAttribute('data-ready', 'true')
}

test('a market order: sized by the server, pending first, filled on the next quote', async ({ page }) => {
  const session = await openWorkspace(page)
  const before = await server(page, session)
  const { bid, ask } = before.trading.quote
  // The ticket shows the quote the server knows at the replay position.
  await expect(page.getByTestId('quote-bid')).toHaveText(bid)
  await expect(page.getByTestId('quote-ask')).toHaveText(ask)
  await expect(page.getByTestId('reference-entry')).toHaveText(ask)
  await expect(page.getByTestId('account-balance')).toContainText('10,000.00')
  await expect(page.getByTestId('submit-order')).toBeDisabled() // nothing to send yet

  await fillBuy(page, ask, 300, 600)
  await expect(page.getByTestId('sl-price-note')).toHaveText('30.0 pips')
  await expect(page.getByTestId('tp-price-note')).toHaveText('60.0 pips')
  await expect(page.getByTestId('summary-lots')).toHaveText('1.00 手')
  await expect(page.getByTestId('summary-risk')).toHaveText('−300.00')
  await expect(page.getByTestId('summary-reward')).toHaveText('+600.00')
  await expect(page.getByTestId('summary-rr')).toHaveText('1 : 2.00')
  await expect(page.getByTestId('submit-order')).toHaveText('模擬買入 1.00 手')
  await page.screenshot({ path: `${M3}/ticket-ready-1440x900-dark.png` })

  await page.getByTestId('submit-order').click()
  await expect(page.getByTestId('ticket-result')).toHaveText('委託 #1 已送出，會在下一筆報價成交。')
  // Accepted, not filled: nothing is open and no margin is used until a later quote.
  await expect(page.getByTestId('count-orders')).toHaveText('1')
  await expect(page.getByTestId('count-positions')).toHaveText('0')
  await expect(page.getByTestId('account-margin')).toContainText('0.00')
  let now = await server(page, session)
  expect(now.trading.orders.map((o) => o.state)).toEqual(['PENDING'])
  expect(now.trading.trades).toEqual([])
  expect(now.session.cursor_utc_ms).toBe(before.session.cursor_utc_ms) // placing an order does not move time
  await page.getByTestId('tab-orders').click()
  await expect(page.getByTestId('order-1')).toContainText('待成交')
  await expect(page.getByTestId('sl-price')).toHaveValue('') // the form is cleared after a success

  await page.getByTestId('replay-step').click()
  await expect(page.getByTestId('count-positions')).toHaveText('1')
  await expect(page.getByTestId('count-orders')).toHaveText('0')
  await expect(page.getByTestId('ticket-result')).toHaveCount(0) // the message was about the earlier moment
  now = await server(page, session)
  const trade = now.trading.trades[0]!
  expect(trade.state).toBe('OPEN')
  await page.getByTestId('tab-positions').click()
  const row = page.getByTestId('position-1')
  await expect(row).toContainText(trade.entry_price)
  await expect(row).toContainText(trade.lots)
  // Every account figure on screen is the server's.
  await expect(page.getByTestId('account-equity')).toContainText(money(now.trading.account.equity))
  await expect(page.getByTestId('account-margin')).toContainText(money(now.trading.account.used_margin))
  await expect(page.getByTestId('account-free-margin')).toContainText(money(now.trading.account.free_margin))
  await expect(page.getByTestId('account-open-risk')).toContainText(money(now.trading.account.open_risk))
  await page.screenshot({ path: `${M3}/position-open-1440x900-dark.png` })
})

test('an invalid order is explained, cannot be sent, and the form is kept', async ({ page }) => {
  const session = await openWorkspace(page)
  const { ask } = (await server(page, session)).trading.quote
  await page.getByTestId('sl-price').fill(shift(ask, 300)) // a buy with its stop above the entry
  await page.getByTestId('tp-price').fill(shift(ask, 600))
  await expect(page.getByTestId('ticket-rejection')).toHaveAttribute('data-code', 'SL_WRONG_SIDE')
  await expect(page.getByTestId('ticket-rejection')).toHaveText('買單的停損必須低於進場價。')
  await expect(page.getByTestId('submit-order')).toBeDisabled()
  await page.screenshot({ path: `${M3}/ticket-rejected-1440x900-dark.png` })

  // Too many decimals never reaches the server as a price.
  await page.getByTestId('sl-price').fill('1.0000001')
  await expect(page.getByTestId('sl-price-note')).toHaveText('最多 5 位小數')
  await expect(page.getByTestId('submit-order')).toBeDisabled()

  // More lots than the risk budget allows.
  await page.getByTestId('sl-price').fill(shift(ask, -300))
  await page.getByTestId('lots').fill('1.50')
  await expect(page.getByTestId('ticket-rejection')).toHaveAttribute('data-code', 'LOTS_ABOVE_RISK')
  await expect(page.getByTestId('submit-order')).toBeDisabled()
  // Fewer is allowed.
  await page.getByTestId('lots').fill('0.25')
  await expect(page.getByTestId('ticket-rejection')).toHaveCount(0)
  await expect(page.getByTestId('summary-risk')).toHaveText('−75.00')
  await expect(page.getByTestId('submit-order')).toHaveText('模擬買入 0.25 手')
  expect((await server(page, session)).trading.orders).toEqual([]) // nothing was sent meanwhile
})

test('a limit order rests, shows on the chart list, and can be cancelled after confirming', async ({ page }) => {
  const session = await openWorkspace(page)
  const { ask } = (await server(page, session)).trading.quote
  await page.getByTestId('type-limit').click()
  await page.getByTestId('limit-price').fill(shift(ask, -5000))
  await page.getByTestId('sl-price').fill(shift(ask, -5300))
  await page.getByTestId('tp-price').fill(shift(ask, -4400))
  await expect(page.getByTestId('ticket-summary')).toHaveAttribute('data-ready', 'true')
  await expect(page.getByTestId('summary-lots')).toHaveText('1.00 手') // sized on the limit price
  await page.getByTestId('submit-order').click()
  await expect(page.getByTestId('ticket-result')).toHaveText('限價委託 #1 已掛出，價格到達時成交。')

  await page.getByTestId('tab-orders').click()
  await page.getByTestId('replay-step').click()
  await page.getByTestId('replay-step').click()
  await expect(page.getByTestId('order-1')).toHaveAttribute('data-state', 'PENDING') // far from the market
  await expect(page.getByTestId('account-margin')).toContainText('0.00')

  await page.getByTestId('cancel-1').click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('撤銷委託 #1？')
  await dialog.getByRole('button', { name: '取消' }).click()
  expect((await server(page, session)).trading.orders[0]!.state).toBe('PENDING') // backing out changes nothing
  await page.getByTestId('cancel-1').click()
  await page.getByRole('dialog').getByRole('button', { name: '確認撤單' }).click()
  await expect(page.getByTestId('panel-notice')).toHaveText('委託 #1 已撤單。')
  await expect(page.getByTestId('order-1')).toHaveAttribute('data-state', 'CANCELLED')
  await expect(page.getByTestId('order-1')).toContainText('已撤單')
  await expect(page.getByTestId('count-orders')).toHaveText('0')
  expect((await server(page, session)).trading.orders[0]).toMatchObject({ state: 'CANCELLED', reason: 'CANCELLED_BY_USER' })
})

test('closing a position: confirmed, closed on the next quote, listed with its result', async ({ page }) => {
  const session = await openWorkspace(page)
  const { ask } = (await server(page, session)).trading.quote
  await fillBuy(page, ask, 3000, 3000)
  await page.getByTestId('lots').fill('0.10')
  await expect(page.getByTestId('submit-order')).toHaveText('模擬買入 0.10 手')
  await page.getByTestId('submit-order').click()
  await page.getByTestId('replay-step').click()
  await page.getByTestId('tab-positions').click()
  await page.getByTestId('close-1').click()
  await page.getByRole('dialog').getByRole('button', { name: '確認平倉' }).click()
  await expect(page.getByTestId('panel-notice')).toHaveText('交易 #1 會在下一筆報價平倉。')
  // Requested, not closed: it has no exit until time moves.
  await expect(page.getByTestId('closing-1')).toBeVisible()
  expect((await server(page, session)).trading.trades[0]).toMatchObject({ state: 'OPEN', exit_price: null })

  await page.getByTestId('replay-step').click()
  await expect(page.getByTestId('count-positions')).toHaveText('0')
  await expect(page.getByTestId('count-trades')).toHaveText('1')
  const closed = (await server(page, session)).trading
  const trade = closed.trades[0]!
  expect(trade).toMatchObject({ state: 'CLOSED', exit_reason: 'MANUAL' })
  await page.getByTestId('tab-trades').click()
  const row = page.getByTestId('trade-1')
  await expect(row).toContainText('手動平倉')
  await expect(row).toContainText(trade.exit_price!)
  const shown = (await page.getByTestId('trade-pnl-1').innerText()).replace('−', '-').replace('+', '')
  expect(Number(shown)).toBeCloseTo(Number(trade.pnl), 2)
  await expect(page.getByTestId('account-balance')).toContainText(money(closed.account.balance))
  await expect(page.getByTestId('account-margin')).toContainText('0.00')
  // Selecting the trade highlights it.
  await row.click()
  await expect(row).toHaveAttribute('aria-selected', 'true')
  await page.screenshot({ path: `${M3}/trade-closed-1440x900-dark.png` })
})

test('placing an order while playing pauses the replay first and places exactly one order', async ({ page }) => {
  const session = await openWorkspace(page)
  const { ask } = (await server(page, session)).trading.quote
  await fillBuy(page, ask, 3000, 3000)
  await page.getByTestId('replay-speed').selectOption('10')
  await page.getByTestId('replay-play').click()
  await expect(page.getByTestId('replay-state')).toHaveText('播放中')
  await expect.poll(async () => (await server(page, session)).session.revision).toBeGreaterThan(4)
  // The quote moved while playing, so wait for a fresh answer before sending.
  await expect(page.getByTestId('ticket-summary')).toHaveAttribute('data-ready', 'true')
  await page.getByTestId('submit-order').click()
  await expect(page.getByTestId('ticket-result')).toHaveAttribute('data-ok', 'true')
  await expect(page.getByTestId('replay-state')).toHaveText('已暫停')
  const after = await server(page, session)
  expect(after.trading.orders).toHaveLength(1)
  await page.waitForTimeout(500)
  expect((await server(page, session)).session.revision).toBe(after.session.revision) // really paused
})

test('an order whose answer is lost can be sent again without being placed twice', async ({ page }) => {
  const session = await openWorkspace(page)
  const { ask } = (await server(page, session)).trading.quote
  await fillBuy(page, ask, 300, 600)
  let dropped = false
  await page.route('**/api/v1/sessions/*/orders', async (route) => {
    if (dropped) return route.continue()
    dropped = true
    await route.fetch() // the server receives and applies it
    await route.abort('connectionreset') // but the answer never arrives
  })
  await page.getByTestId('submit-order').click()
  await expect(page.getByTestId('ticket-result')).toHaveAttribute('data-ok', 'false')
  await expect(page.getByTestId('ticket-result')).toHaveText('無法連線到伺服器，請檢查網路後重試。')
  await expect(page.getByTestId('sl-price')).toHaveValue(shift(ask, -300)) // the form is kept
  expect((await server(page, session)).trading.orders).toHaveLength(1)

  await page.getByTestId('submit-order').click()
  await expect(page.getByTestId('ticket-result')).toHaveText('委託 #1 已送出，會在下一筆報價成交。')
  expect((await server(page, session)).trading.orders).toHaveLength(1)
  await expect(page.getByTestId('count-orders')).toHaveText('1')
})

test('a price can be taken from a click on the chart, and Esc backs out', async ({ page }) => {
  await openWorkspace(page)
  await page.getByTestId('sl-price-pick').click()
  await expect(page.getByTestId('tool-hint')).toContainText('選停損價')
  await page.keyboard.press('Escape')
  await expect(page.getByTestId('tool-hint')).toHaveText('')

  await page.getByTestId('tp-price-pick').click()
  const chart = page.getByTestId('chart-confirm')
  const box = (await chart.boundingBox())!
  await page.mouse.click(box.x + box.width * 0.4, box.y + box.height * 0.3)
  await expect(page.getByTestId('tp-price')).toHaveValue(/^\d\.\d{5}$/)
  await expect(page.getByTestId('tool-hint')).not.toContainText('點圖表') // one click, one price
  // It is a price from the chart's scale: between the lowest and highest price drawn.
  const picked = Number(await page.getByTestId('tp-price').inputValue())
  const range = await page.evaluate(() => {
    const charts = (window as unknown as { __tactovynCharts: Map<string, { getDataList: () => { high: number; low: number }[] }> }).__tactovynCharts
    const bars = charts.get('confirm')!.getDataList()
    return { low: Math.min(...bars.map((b) => b.low)), high: Math.max(...bars.map((b) => b.high)) }
  })
  expect(picked).toBeGreaterThan(range.low * 0.98)
  expect(picked).toBeLessThan(range.high * 1.02)
  // Picking a price does not leave a drawing behind.
  await expect(page.getByLabel('繪圖工具')).toHaveAttribute('data-drawing-count', '0')
})

test('leaving a price pick: right-click, the button on the chart, Esc while typing; dragging the chart picks nothing', async ({ page }) => {
  await openWorkspace(page)
  const pick = page.getByTestId('sl-price-pick')
  const picking = (on: boolean) => expect(pick).toHaveAttribute('aria-pressed', String(on))
  const chart = page.getByTestId('chart-anchor')
  const box = (await chart.boundingBox())!
  const at = { x: box.x + box.width * 0.4, y: box.y + box.height * 0.6 }

  await pick.click()
  await picking(true)
  await page.mouse.click(at.x, at.y, { button: 'right' })
  await picking(false)

  await pick.click()
  await expect(page.getByTestId('pick-banner-anchor')).toContainText('點一下選擇停損價')
  await page.getByTestId('pick-cancel-anchor').click()
  await picking(false)
  await expect(page.getByTestId('pick-banner-anchor')).toHaveCount(0)

  await pick.click()
  await page.getByTestId('lots').click()
  await page.keyboard.press('Escape')
  await picking(false)

  // Moving the chart to find the price leaves the pick waiting; the click after it counts.
  await pick.click()
  await page.mouse.move(at.x, at.y)
  await page.mouse.down()
  await page.mouse.move(at.x + 90, at.y + 30, { steps: 6 })
  await page.mouse.up()
  await expect(page.getByTestId('sl-price')).toHaveValue('')
  await picking(true)
  await page.mouse.click(at.x, at.y)
  await expect(page.getByTestId('sl-price')).toHaveValue(/^\d\.\d{5}$/)
  await picking(false)

  // A pick for the limit price does not outlive the limit price field.
  await page.getByTestId('type-limit').click()
  await page.getByTestId('limit-price-pick').click()
  await page.getByTestId('type-market').click()
  await expect(page.getByTestId('pick-banner-anchor')).toHaveCount(0)
})

/** Click along a price line's label until its × answers. */
async function clickLineClose(page: Page, price: number, done: () => Promise<boolean>) {
  const box = (await page.getByTestId('chart-anchor').boundingBox())!
  const y = await page.evaluate((value) => {
    const charts = (window as unknown as { __tactovynCharts: Map<string, { convertToPixel: (p: unknown, o: unknown) => { y: number } }> }).__tactovynCharts
    return charts.get('anchor')!.convertToPixel({ value }, { paneId: 'candle_pane' }).y
  }, price)
  for (let x = 90; x < 260 && !(await done()); x += 14) {
    await page.mouse.move(box.x + x, box.y + y - 10, { steps: 2 })
    await page.mouse.click(box.x + x, box.y + y - 10)
  }
  expect(await done()).toBe(true)
}

test('a picked price can be taken back: Esc, the × on its line, the × in its field, clearing the ticket', async ({ page }) => {
  await openWorkspace(page)
  const box = (await page.getByTestId('chart-anchor').boundingBox())!
  const sl = page.getByTestId('sl-price')
  const pickAt = async (field: string, fy: number) => {
    await page.getByTestId(`${field}-pick`).click()
    await page.mouse.click(box.x + box.width * 0.4, box.y + box.height * fy)
    await expect(page.getByTestId(field)).toHaveValue(/^\d\.\d{5}$/)
    return page.getByTestId(field).inputValue()
  }

  // Esc goes back to what was there: another price, or nothing.
  const first = await pickAt('sl-price', 0.7)
  await expect(page.getByTestId('tool-hint')).toContainText('Esc 退回')
  await pickAt('sl-price', 0.5)
  await page.keyboard.press('Escape')
  await expect(sl).toHaveValue(first)
  await expect(page.getByTestId('tool-hint')).toHaveText('')
  await page.keyboard.press('Escape') // once only: the earlier price is not this pick
  await expect(sl).toHaveValue(first)

  // Once the ticket was edited, Esc no longer touches the price.
  const second = await pickAt('sl-price', 0.65)
  await page.getByTestId('lots').fill('0.10')
  await page.keyboard.press('Escape')
  await expect(sl).toHaveValue(second)

  await pickAt('tp-price', 0.25)
  await page.mouse.move(box.x + box.width * 0.9, box.y + box.height * 0.9)
  await page.screenshot({ path: `${M3}/draft-lines-cancel-1440x900-dark.png` })
  await clickLineClose(page, Number(second), async () => (await sl.inputValue()) === '')
  await expect(page.getByTestId('tp-price')).not.toHaveValue('')

  await page.getByTestId('tp-price-clear').click()
  await expect(page.getByTestId('tp-price')).toHaveValue('')
  await expect(page.getByTestId('tp-price-clear')).toHaveCount(0)

  await pickAt('sl-price', 0.7)
  await page.getByTestId('clear-ticket').click()
  await expect(sl).toHaveValue('')
  await expect(page.getByTestId('lots')).toHaveValue('')
  await expect(page.getByTestId('clear-ticket')).toBeDisabled()
})

test('a pending limit order can be cancelled from its line on the chart, after confirming', async ({ page }) => {
  const session = await openWorkspace(page)
  const { ask } = (await server(page, session)).trading.quote
  const limit = shift(ask, -400)
  await page.getByTestId('type-limit').click()
  await page.getByTestId('limit-price').fill(limit)
  await page.getByTestId('sl-price').fill(shift(ask, -700))
  await page.getByTestId('tp-price').fill(shift(ask, 200))
  await page.getByTestId('submit-order').click()
  await expect(page.getByTestId('count-orders')).toHaveText('1')

  const dialog = page.getByRole('dialog')
  const asked = async () => dialog.isVisible()
  await clickLineClose(page, Number(limit), asked)
  await expect(dialog).toContainText('撤銷委託 #1？')
  await dialog.getByRole('button', { name: '取消' }).click()
  await expect(dialog).toHaveCount(0)
  expect((await server(page, session)).trading.orders[0]!.state).toBe('PENDING')

  await clickLineClose(page, Number(limit), asked)
  await dialog.getByRole('button', { name: '確認撤單' }).click()
  await expect(page.getByTestId('panel-notice')).toHaveText('委託 #1 已撤單。')
  await expect(page.getByTestId('count-orders')).toHaveText('0')
  expect((await server(page, session)).trading.orders[0]!.state).toBe('CANCELLED')
})

test('when the period ends the ticket closes and an open trade is shown as not closed', async ({ page }) => {
  const session = await createSession(page, { start_date: '2025-03-28', end_date: '2025-03-28' })
  await page.goto(`/sessions/${session.id}`)
  await expect(page.getByTestId('chart-anchor')).toHaveAttribute('data-status', 'ready')
  const { ask } = (await server(page, session)).trading.quote
  await fillBuy(page, ask, 6000, 6000)
  await page.getByTestId('lots').fill('0.05')
  await expect(page.getByTestId('submit-order')).toHaveText('模擬買入 0.05 手')
  await page.getByTestId('submit-order').click()
  await expect(page.getByTestId('ticket-result')).toHaveAttribute('data-ok', 'true')
  await page.getByTestId('replay-unit').selectOption('1H')
  await page.getByTestId('replay-speed').selectOption('10')
  await page.getByTestId('replay-play').click()
  await expect(page.getByTestId('replay-state')).toHaveText('已完成', { timeout: 30_000 })

  const end = (await server(page, session)).trading
  expect(end.trades[0]).toMatchObject({ state: 'OPEN_AT_BACKTEST_END', exit_price: null, pnl: null })
  await expect(page.getByTestId('account-balance')).toContainText('10,000.00') // nothing was realised
  await expect(page.getByTestId('count-positions')).toHaveText('0')
  await page.getByTestId('tab-trades').click()
  await expect(page.getByTestId('trade-1')).toContainText('期末未平倉')
  await expect(page.getByTestId('trade-1')).toContainText('不計入績效')
  await expect(page.getByTestId('ticket-completed')).toBeVisible()
  await expect(page.getByTestId('sl-price')).toBeDisabled()
  await expect(page.getByTestId('submit-order')).toBeDisabled()
  await page.screenshot({ path: `${M3}/period-ended-1440x900-dark.png` })
})

test('an automatic session has no order ticket', async ({ page }) => {
  await openWorkspace(page, { mode: 'AUTO' })
  await expect(page.getByTestId('order-ticket')).toHaveCount(0)
  await expect(page.getByTestId('account-bar')).toHaveCount(0)
  await expect(page.getByTestId('toggle-ticket')).toHaveCount(0)
})

for (const [width, height] of VIEWPORTS) {
  test(`trading layout fits ${width}x${height}, in both themes`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    const session = await createSession(page)
    await page.goto(`/sessions/${session.id}`)
    await expect(page.getByTestId('chart-anchor')).toHaveAttribute('data-status', 'ready')
    const { ask } = (await server(page, session)).trading.quote
    await fillBuy(page, ask, 300, 600)
    await page.getByTestId('submit-order').click()
    await page.getByTestId('replay-step').click()
    await page.getByTestId('tab-positions').click()
    await expect(page.getByTestId('position-1')).toBeVisible()
    await fillBuy(page, ask, 250, 500)
    await expectNoPageOverflow(page)
    // The button that sends the order is always reachable without scrolling the page.
    await expect(page.getByTestId('submit-order')).toBeInViewport({ ratio: 1 })
    await expect(page.getByTestId('account-open-risk')).toBeInViewport({ ratio: 1 })
    await page.screenshot({ path: `${M3}/trading-${width}x${height}-dark.png` })
    await page.getByTestId('theme-toggle').click()
    await page.waitForTimeout(350) // colour transitions
    await page.screenshot({ path: `${M3}/trading-${width}x${height}-light.png` })
    await page.getByTestId('theme-toggle').click()

    // Hiding the ticket and the tables gives the room back to the charts.
    const before = (await page.getByTestId('chart-anchor').boundingBox())!
    await page.getByTestId('toggle-ticket').click()
    await page.getByTestId('panel-toggle').click()
    await expect(page.getByTestId('order-ticket')).toHaveCount(0)
    await expect(page.getByTestId('positions-table')).toHaveCount(0)
    const after = (await page.getByTestId('chart-anchor').boundingBox())!
    expect(after.height).toBeGreaterThan(before.height)
    await expectNoPageOverflow(page)
  })
}
