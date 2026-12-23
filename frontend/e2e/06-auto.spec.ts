import { expect, type Page } from '@playwright/test'
import { chartsReady, createSession, expectNoPageOverflow, openWorkspace, SHOTS, VIEWPORTS, type CreatedSession } from './helpers'
import { test } from './test'

test.use({ viewport: { width: 1440, height: 900 } })

const M5 = `${SHOTS}/../m5`
const AUTO = {
  mode: 'AUTO',
  anchor_timeframe: '15m',
  confirm_timeframe: '5m',
  execution: { sl_mode: 'FIXED_PIPS', sl_pips: '8', tp_rr: '2' },
}

const bar = (page: Page) => page.getByTestId('auto-run')

async function get<T>(page: Page, session: CreatedSession, path: string): Promise<T> {
  return (await (await page.request.get(`/api/v1/sessions/${session.id}/${path}`)).json()) as T
}

interface Intent {
  signal_id: string
  outcome: string
  order_id: number | null
}
interface Book {
  trading: {
    account: { balance: string }
    orders: { id: number; state: string; source: string }[]
    trades: { id: number; state: string }[]
  }
}

test('run an automatic backtest from the page and read its result', async ({ page }) => {
  const session = await openWorkspace(page, AUTO)
  await expect(bar(page)).toHaveAttribute('data-state', 'NONE')
  await expect(page.getByTestId('auto-policy')).toHaveText('固定停損 8 pips · 停利 2R · 每筆風險 3%')
  await expect(page.getByTestId('auto-session-state')).toHaveText('尚未執行')
  // Before it runs there is no account, no trades and no way to trade by hand.
  await expect(page.getByTestId('account-bar')).toHaveCount(0)
  await expect(page.getByTestId('trading-panel')).toHaveCount(0)
  await expect(page.getByTestId('order-ticket')).toHaveCount(0)
  await page.screenshot({ path: `${M5}/auto-not-run-1440x900-dark.png` })

  await page.getByTestId('auto-start').click()
  await expect(bar(page)).toHaveAttribute('data-state', 'COMPLETED', { timeout: 60_000 })
  await expect(bar(page)).toContainText('歷史結果')
  await expect(page.getByTestId('auto-session-state')).toHaveText('已完成')
  await expect(page.getByTestId('auto-start')).toHaveCount(0)
  await expect(page.getByTestId('order-ticket')).toHaveCount(0)
  await chartsReady(page)

  // What is shown equals what the run stored.
  const intents = await get<Intent[]>(page, session, 'intents')
  const book = await get<Book>(page, session, 'trading')
  expect(intents.length).toBeGreaterThan(1)
  expect(book.trading.orders.every((order) => order.source === 'AUTO')).toBe(true)
  const finished = book.trading.trades.filter((trade) => trade.state !== 'OPEN').length
  expect(finished).toBeGreaterThan(0)
  await expect(page.getByTestId('count-trades')).toHaveText(String(finished))
  await expect(page.getByTestId('count-signals')).toHaveText(String(intents.length))
  await expect(page.getByTestId('account-balance')).toContainText(
    Number(book.trading.account.balance).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
  )

  await page.getByTestId('tab-signals').click()
  const signalRows = page.locator('[data-testid=signal-row][data-outcome=SIGNAL]')
  await expect(signalRows).toHaveCount(intents.length)
  // Every signal says what was done with it.
  const placed = intents.filter((intent) => intent.outcome === 'ORDER')
  for (const intent of placed) {
    await expect(page.getByTestId('signal-intent').filter({ hasText: `委託 #${intent.order_id}` })).toHaveCount(1)
  }
  await signalRows.last().click()
  await page.waitForTimeout(500)
  await page.screenshot({ path: `${M5}/auto-completed-signals-1440x900-dark.png` })
  await page.getByTestId('tab-trades').click()
  await expect(page.locator('[data-testid^=trade-pnl-]')).toHaveCount(finished)
  await page.waitForTimeout(300)
  await page.screenshot({ path: `${M5}/auto-completed-trades-1440x900-dark.png` })

  // Leaving and coming back shows the same result.
  await page.goto('/')
  await expect(page.locator('tbody span', { hasText: '已完成' }).first()).toBeVisible()
  await page.goto(`/sessions/${session.id}`)
  await expect(bar(page)).toHaveAttribute('data-state', 'COMPLETED')
  await expect(page.getByTestId('count-trades')).toHaveText(String(finished))
})

/** The job states a real run passes through too quickly to look at are shown from a
 * prepared answer; the server's side of them is covered by the integration tests. */
function job(state: string, extra: Record<string, unknown> = {}) {
  return {
    state,
    attempt: 1,
    progress_utc_ms: Date.UTC(2025, 2, 23, 4, 0),
    start_utc_ms: Date.UTC(2025, 2, 18, 16, 0),
    end_exclusive_utc_ms: Date.UTC(2025, 2, 31, 16, 0),
    progress_pct: 34.6,
    cancel_requested: false,
    error_code: null,
    error_message: null,
    queued_at: '2025-04-01T00:00:00Z',
    started_at: '2025-04-01T00:00:01Z',
    finished_at: null,
    ...extra,
  }
}

async function showJob(page: Page, session: CreatedSession, body: Record<string, unknown>) {
  const real = await get<{ session: Record<string, unknown> }>(page, session, 'job')
  await page.route(`**/api/v1/sessions/${session.id}/job`, (route) =>
    route.fulfill({ json: { session: { ...real.session, state: body.state }, job: body } }),
  )
}

test('a running backtest shows measured progress and can be cancelled', async ({ page }) => {
  const session = await createSession(page, AUTO)
  await showJob(page, session, job('RUNNING'))
  await page.goto(`/sessions/${session.id}`)
  await expect(bar(page)).toHaveAttribute('data-state', 'RUNNING')
  await expect(page.getByTestId('auto-status')).toHaveText('執行中')
  await expect(page.getByTestId('auto-progress')).toHaveText('34.6% · 已處理到 2025-03-23 12:00')
  await expect(page.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '34.6')
  await expect(page.getByTestId('auto-session-state')).toHaveText('執行中')
  await page.waitForTimeout(350)
  await page.screenshot({ path: `${M5}/auto-running-1440x900-dark.png` })

  const cancelRequest = page.waitForRequest((request) => request.url().endsWith('/job/cancel') && request.method() === 'POST')
  await page.route(`**/api/v1/sessions/${session.id}/job/cancel`, (route) =>
    route.fulfill({ json: { session: { id: session.id, state: 'RUNNING' }, job: job('RUNNING', { cancel_requested: true }) } }),
  )
  await page.getByTestId('auto-cancel').click()
  await cancelRequest
})

test('a cancel request in progress cannot be sent twice', async ({ page }) => {
  const session = await createSession(page, AUTO)
  await showJob(page, session, job('RUNNING', { cancel_requested: true }))
  await page.goto(`/sessions/${session.id}`)
  await expect(page.getByTestId('auto-status')).toHaveText('正在取消…')
  await expect(page.getByTestId('auto-cancel')).toBeDisabled()
})

test('a failed backtest says why, shows no result, and can be run again', async ({ page }) => {
  const session = await createSession(page, AUTO)
  await showJob(
    page,
    session,
    job('FAILED', { error_code: 'WORKER_STOPPED', error_message: '程式在執行途中停止，這次執行沒有完成。可以重新執行。', finished_at: '2025-04-01T00:01:00Z' }),
  )
  await page.goto(`/sessions/${session.id}`)
  await expect(bar(page)).toHaveAttribute('data-state', 'FAILED')
  await expect(page.getByTestId('auto-status')).toHaveText('執行失敗')
  await expect(page.getByTestId('auto-outcome')).toContainText('程式在執行途中停止')
  await expect(page.getByTestId('auto-outcome')).toContainText('沒有產生任何結果')
  await expect(page.getByTestId('account-bar')).toHaveCount(0)
  await page.waitForTimeout(350)
  await page.screenshot({ path: `${M5}/auto-failed-1440x900-dark.png` })

  // "Run again" really runs it: the prepared answer is removed and the server takes over.
  await page.unroute(`**/api/v1/sessions/${session.id}/job`)
  await page.getByTestId('auto-start').click()
  await expect(bar(page)).toHaveAttribute('data-state', 'COMPLETED', { timeout: 60_000 })
})

test('a queued backtest cancelled before it starts leaves no result', async ({ page }) => {
  const session = await createSession(page, AUTO)
  await showJob(page, session, job('CANCELLED', { finished_at: '2025-04-01T00:01:00Z', started_at: null }))
  await page.goto(`/sessions/${session.id}`)
  await expect(bar(page)).toHaveAttribute('data-state', 'CANCELLED')
  await expect(page.getByTestId('auto-status')).toHaveText('已取消')
  await expect(page.getByTestId('auto-outcome')).toContainText('沒有產生任何結果')
  await expect(page.getByTestId('auto-start')).toHaveText('重新執行')
})

for (const [width, height] of VIEWPORTS.slice(1)) {
  test(`automatic result fits at ${width}x${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    const session = await createSession(page, AUTO)
    await page.goto(`/sessions/${session.id}`)
    await page.getByTestId('auto-start').click()
    await expect(bar(page)).toHaveAttribute('data-state', 'COMPLETED', { timeout: 60_000 })
    await page.getByTestId('tab-signals').click()
    await expect(page.getByTestId('signals-table')).toBeVisible()
    await expectNoPageOverflow(page)
    await page.waitForTimeout(400)
    await page.screenshot({ path: `${M5}/auto-completed-${width}x${height}-dark.png` })
  })
}
