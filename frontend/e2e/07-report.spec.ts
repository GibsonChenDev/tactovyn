import { expect, type Page } from '@playwright/test'
import { chartsReady, createSession, SHOTS, VIEWPORTS, type CreatedSession } from './helpers'
import { test } from './test'

test.use({ viewport: { width: 1440, height: 900 } })

const M6 = `${SHOTS}/../m6`
const AUTO = {
  mode: 'AUTO',
  anchor_timeframe: '15m',
  confirm_timeframe: '5m',
  execution: { sl_mode: 'FIXED_PIPS', sl_pips: '8', tp_rr: '2' },
}

interface ReportJson {
  performance: { closed: number; net_pnl: string; return_pct: string; win_rate_pct: string | null; max_consecutive_sl: number; open_at_end: number }
  account: { max_equity_drawdown_pct: number }
  counts: { signals_total: number }
  trades: { id: number; entry_ts_ms: number; pnl: string | null; side: string }[]
}
interface StudyJson {
  valid: number
  total: number
  largest_target_meeting_threshold: string | null
  targets: { target: string; hit: number; stopped: number; unresolved: number; hit_rate_pct: string | null }[]
}

async function get<T>(page: Page, session: CreatedSession, path: string): Promise<T> {
  const response = await page.request.get(`/api/v1/sessions/${session.id}/${path}`)
  expect(response.status()).toBe(200)
  return (await response.json()) as T
}

/** An automatic backtest, run to completion through the API. */
async function completedAuto(page: Page, overrides: Record<string, unknown> = {}): Promise<CreatedSession> {
  const session = await createSession(page, { ...AUTO, ...overrides })
  expect((await page.request.post(`/api/v1/sessions/${session.id}/run`)).status()).toBe(202)
  await expect
    .poll(async () => (await get<{ session: { state: string } }>(page, session, 'job')).session.state, { timeout: 60_000 })
    .toBe('COMPLETED')
  return session
}

const signed = (value: string, digits = 2) => {
  const number = Number(value)
  const text = Math.abs(number).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })
  return number === 0 ? text : `${number > 0 ? '+' : '−'}${text}`
}

async function scrollShot(page: Page, path: string) {
  await page.waitForTimeout(300)
  await page.screenshot({ path })
}

test('the report shows what the engine stored, on every tab', async ({ page }) => {
  const errors: string[] = []
  page.on('console', (message) => message.type() === 'error' && errors.push(message.text()))
  page.on('pageerror', (error) => errors.push(error.message))
  const session = await completedAuto(page)
  const report = await get<ReportJson>(page, session, 'report')
  const p = report.performance
  expect(p.closed).toBeGreaterThan(1)

  // Reached from the workspace of the finished backtest.
  await page.goto(`/sessions/${session.id}`)
  await chartsReady(page)
  await page.getByTestId('open-report').click()
  await expect(page.getByTestId('report')).toHaveAttribute('data-session-id', session.id)
  await expect(page.getByTestId('report-title')).toHaveText(session.name)
  await expect(page.getByTestId('provisional-badge')).toBeVisible()
  await expect(page.getByTestId('synthetic-badge')).toBeVisible()
  await expect(page.getByTestId('report-provisional')).toHaveCount(0)
  await expect(page.getByTestId('report-assumptions')).toContainText('固定停損 8 pips · 停利 2R')
  await expect(page.getByTestId('report-assumptions')).toContainText('不含手續費')

  await expect(page.getByTestId('kpi-net-pnl')).toContainText(signed(p.net_pnl))
  await expect(page.getByTestId('kpi-return')).toContainText(`${signed(p.return_pct)}%`)
  await expect(page.getByTestId('kpi-win-rate')).toContainText(`${p.win_rate_pct}%`)
  await expect(page.getByTestId('kpi-drawdown')).toContainText(`${report.account.max_equity_drawdown_pct.toFixed(2)}%`)
  await expect(page.getByTestId('kpi-consecutive-sl')).toContainText(String(p.max_consecutive_sl))
  await expect(page.getByTestId('kpi-trades')).toContainText(String(p.closed))

  await expect(page.getByTestId('equity-chart').locator('canvas')).toBeVisible()
  await expect(page.getByTestId('drawdown-chart').locator('canvas')).toBeVisible()
  await expect(page.getByTestId('more-stats')).toHaveCount(0)
  await scrollShot(page, `${M6}/report-overview-1440x900-dark.png`)
  await page.getByTestId('more-stats-toggle').click()
  await expect(page.getByTestId('more-stats')).toContainText('獲利因子')

  // Hovering the curve shows the values at that moment.
  const box = (await page.getByTestId('equity-chart').boundingBox())!
  await page.mouse.move(box.x + box.width * 0.6, box.y + box.height * 0.5)
  await expect(page.getByTestId('equity-chart')).toContainText('淨值')
  await expect(page.getByTestId('equity-chart')).toContainText('餘額')

  // Trades: every trade listed, filters and sorting work on the same rows.
  await page.getByTestId('report-tab-trades').click()
  const rows = page.getByTestId('report-trade-row')
  await expect(page.getByTestId('pager-total')).toHaveText(`共 ${report.trades.length} 筆`)
  await expect(rows).toHaveCount(Math.min(report.trades.length, 25))
  await scrollShot(page, `${M6}/report-trades-1440x900-dark.png`)
  await page.getByTestId('trade-filter-side').selectOption('BUY')
  await expect(page.getByTestId('pager-total')).toHaveText(`共 ${report.trades.filter((t) => t.side === 'BUY').length} 筆`)
  await page.getByTestId('trade-filter-side').selectOption('')
  await page.getByTestId('sort-pnl').click()
  const best = [...report.trades].filter((t) => t.pnl !== null).sort((a, b) => Number(b.pnl) - Number(a.pnl))[0]!
  await expect(rows.first()).toHaveAttribute('data-trade-id', String(best.id))

  // A note is saved and survives a reload; the figures do not move.
  await rows.first().getByTestId('trade-note').click()
  await page.getByTestId('trade-note-input').fill('進場太早')
  await page.getByTestId('trade-note-input').press('Enter')
  await expect(rows.first().getByTestId('trade-note')).toHaveText('進場太早')
  await page.reload()
  await expect(page.getByTestId('kpi-net-pnl')).toContainText(signed(p.net_pnl))
  await page.getByTestId('report-tab-trades').click()
  await expect(page.locator(`[data-trade-id="${best.id}"]`).getByTestId('trade-note')).toHaveText('進場太早')

  // Signals: the same list as the workspace, with what became of each.
  await page.getByTestId('report-tab-signals').click()
  await expect(page.getByTestId('report-signal-counts')).toContainText(`訊號 ${report.counts.signals_total} 個`)
  await expect(page.locator('[data-testid=signal-row][data-outcome=SIGNAL]')).toHaveCount(report.counts.signals_total)

  // A row of the trade list opens the chart at that trade.
  await page.getByTestId('report-tab-trades').click()
  await page.locator(`[data-trade-id="${report.trades[0]!.id}"]`).click()
  await expect(page).toHaveURL(new RegExp(`/sessions/${session.id}\\?at=${report.trades[0]!.entry_ts_ms}$`))
  await chartsReady(page)
  await expect
    .poll(() =>
      page.evaluate((at) => {
        const charts = (window as unknown as { __tactovynCharts: Map<string, { getVisibleRange(): { from: number; to: number }; getDataList(): { timestamp: number }[] }> }).__tactovynCharts
        return [...charts.values()].every((chart) => {
          const { from, to } = chart.getVisibleRange()
          const data = chart.getDataList()
          return data[from] !== undefined && data[from]!.timestamp <= at && at <= (data[Math.min(to, data.length) - 1]?.timestamp ?? 0)
        })
      }, report.trades[0]!.entry_ts_ms),
    )
    .toBe(true)
  expect(errors).toEqual([])
})

test('RR analysis: cohorts, targets, threshold and grid', async ({ page }) => {
  const session = await completedAuto(page)
  const signals = await get<StudyJson>(page, session, 'rr?cohort=SIGNALS')
  const trades = await get<StudyJson>(page, session, 'rr?cohort=TRADES')
  expect(signals.valid).toBeGreaterThan(1)
  await page.goto(`/sessions/${session.id}/report`)
  await page.getByTestId('report-tab-rr').click()

  const study = page.getByTestId('rr-study')
  await expect(study).toHaveAttribute('data-cohort', 'SIGNALS')
  await expect(page.getByTestId('rr-kpi-valid')).toContainText(String(signals.valid))
  await expect(page.getByTestId('rr-kpi-valid')).toContainText(`母體 ${signals.total} 筆`)
  const targetRows = page.getByTestId('rr-target-row')
  await expect(targetRows).toHaveCount(20)
  for (const index of [0, 1, 3, 19]) {
    const target = signals.targets[index]!
    const row = targetRows.nth(index)
    await expect(row.getByTestId('rr-hit-rate')).toHaveText(`${target.hit_rate_pct}%`)
    await expect(row).toContainText(`${target.hit}／${target.stopped}／${target.unresolved}`)
  }
  const meeting = signals.largest_target_meeting_threshold
  await expect(page.getByTestId('rr-kpi-threshold')).toContainText(meeting === null ? 'N/A' : `${Number(meeting)}R`)
  await expect(page.locator('[data-testid=rr-target-row][data-highlighted=true]')).toHaveCount(meeting === null ? 0 : 1)
  await expect(page.getByTestId('rr-samples').getByTestId('rr-sample-row')).toHaveCount(Math.min(signals.valid, 25))
  await scrollShot(page, `${M6}/report-rr-signals-1440x900-dark.png`)

  // Hovering a bar spells the three outcomes out.
  await targetRows.first().locator('[tabindex="0"]').hover()
  await expect(page.getByRole('tooltip')).toContainText(`先達目標 ${signals.targets[0]!.hit} 筆`)
  await page.mouse.move(0, 0)

  await page.getByTestId('rr-cohort-trades').click()
  await expect(study).toHaveAttribute('data-cohort', 'TRADES')
  await expect(page.getByTestId('rr-kpi-valid')).toContainText(`母體 ${trades.total} 筆`)
  await expect(page.getByTestId('rr-cohort-text')).toContainText('實際成交')

  // A custom grid and threshold.
  await page.getByTestId('rr-step').fill('0.01')
  await expect(page.getByTestId('rr-params-error')).toContainText('最多 100 個級距')
  await expect(page.getByTestId('rr-apply')).toBeDisabled()
  await page.getByTestId('rr-low').fill('1')
  await page.getByTestId('rr-high').fill('3')
  await page.getByTestId('rr-step').fill('1')
  await page.getByTestId('rr-threshold').fill('0.1')
  await expect(page.getByTestId('rr-params-error')).toHaveCount(0)
  await page.getByTestId('rr-apply').click()
  await expect(targetRows).toHaveCount(3)
  const custom = await get<StudyJson>(page, session, 'rr?cohort=TRADES&low=1&high=3&step=1&threshold=0.1')
  await expect(page.getByTestId('rr-kpi-threshold')).toContainText(
    custom.largest_target_meeting_threshold === null ? 'N/A' : `${Number(custom.largest_target_meeting_threshold)}R`,
  )

  // Both CSV files download and carry the same session.
  for (const [testId, name] of [['rr-csv', /^tactovyn-rr-trades-/], ['report-csv', /^tactovyn-trades-/]] as const) {
    const download = page.waitForEvent('download')
    await page.getByTestId(testId).click()
    expect((await download).suggestedFilename()).toMatch(name)
  }

  await page.emulateMedia({ colorScheme: 'light' })
  await page.evaluate(() => localStorage.setItem('tactovyn.theme', 'light'))
  await page.reload()
  await page.getByTestId('report-tab-rr').click()
  await expect(targetRows).toHaveCount(20)
  await scrollShot(page, `${M6}/report-rr-signals-1440x900-light.png`)
  await page.evaluate(() => localStorage.setItem('tactovyn.theme', 'dark'))
})

test('a manual backtest in progress has a provisional report, an unfinished automatic one has none', async ({ page }) => {
  // Its own period, so no finished backtest shares its conditions.
  const manual = await createSession(page, { anchor_timeframe: '15m', confirm_timeframe: '5m', start_date: '2025-03-21' })
  await page.goto(`/sessions/${manual.id}/report`)
  await expect(page.getByTestId('report-provisional')).toContainText('還在進行中')
  await expect(page.getByTestId('kpi-win-rate')).toContainText('N/A')
  await expect(page.getByTestId('kpi-trades')).toContainText('0')
  await expect(page.getByTestId('curve-empty')).toBeVisible()
  await expect(page.getByTestId('comparable-empty')).toBeVisible()
  await page.getByTestId('report-tab-trades').click()
  await expect(page.getByTestId('trades-empty')).toBeVisible()
  await page.getByTestId('report-tab-rr').click()
  await expect(page.getByTestId('rr-provisional')).toBeVisible()
  await expect(page.getByTestId('rr-empty')).toBeVisible()
  await scrollShot(page, `${M6}/report-manual-empty-1440x900-dark.png`)

  const draft = await createSession(page, AUTO)
  await page.goto(`/sessions/${draft.id}`)
  await chartsReady(page)
  await expect(page.getByTestId('open-report')).toHaveCount(0)
  await page.goto(`/sessions/${draft.id}/report`)
  await expect(page.getByText('自動回測完成後才有報表')).toBeVisible()
  await expect(page.getByTestId('report-kpis')).toHaveCount(0)
})

test('the list of backtests shows the realised return and links to the report', async ({ page }) => {
  const session = await completedAuto(page, { name: `報表列表檢查 ${Date.now()}` })
  const report = await get<ReportJson>(page, session, 'report')
  await page.goto('/')
  await page.getByTestId('filter-text').fill(session.name)
  const row = page.getByTestId('session-row')
  await expect(row).toHaveCount(1)
  await expect(row.getByTestId('session-return')).toHaveText(`${signed(report.performance.return_pct)}%`)
  await row.getByTestId('session-report').click()
  await expect(page.getByTestId('report')).toHaveAttribute('data-session-id', session.id)
})

for (const [width, height] of VIEWPORTS) {
  test(`report layout at ${width}x${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    const session = await completedAuto(page)
    await page.goto(`/sessions/${session.id}/report`)
    await expect(page.getByTestId('equity-chart').locator('canvas')).toBeVisible()
    for (const tab of ['overview', 'rr', 'trades', 'signals']) {
      await page.getByTestId(`report-tab-${tab}`).click()
      if (tab === 'rr') await expect(page.getByTestId('rr-targets')).toBeVisible()
      // The page itself never scrolls sideways; wide tables scroll inside their card.
      const overflow = await page.evaluate(() => {
        const main = document.querySelector('main')!
        return main.scrollWidth > main.clientWidth || document.documentElement.scrollWidth > window.innerWidth
      })
      expect(overflow, `${tab} at ${width}`).toBe(false)
    }
    await page.getByTestId('report-tab-overview').click()
    await scrollShot(page, `${M6}/report-overview-${width}x${height}-dark.png`)
  })
}
