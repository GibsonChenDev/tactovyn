import { expect, type Page } from '@playwright/test'
import { createSession, SHOTS, type CreatedSession } from './helpers'
import { test } from './test'

/**
 * Desktop program and cloud report service together: two real services with separate
 * databases. The desktop one links to the cloud one and uploads; the cloud one shows it.
 */
test.use({ viewport: { width: 1440, height: 900 } })
test.describe.configure({ mode: 'serial' })

const M7 = `${SHOTS}/../m7`
const CLOUD = 'http://127.0.0.1:8011'
const INVESTOR = { username: 'e2e-investor', password: 'e2e-investor-password' }
const OTHER = { username: 'e2e-other', password: 'e2e-other-password' }
const ADMIN = { username: 'e2e-admin', password: 'e2e-admin-password' }
const NEW_PASSWORD = 'e2e-investor-new-password'
const AUTO = {
  mode: 'AUTO',
  anchor_timeframe: '15m',
  confirm_timeframe: '5m',
  execution: { sl_mode: 'FIXED_PIPS', sl_pips: '8', tp_rr: '2' },
  name: '雲端上傳檢查 EURUSD',
  // A period no other test uses, so the numbers below belong to this backtest alone.
  start_date: '2025-03-10',
  end_date: '2025-03-21',
}

let uploaded: CreatedSession

async function signIn(page: Page, who: { username: string; password: string }, password = who.password) {
  await page.getByTestId('login-username').fill(who.username)
  await page.getByTestId('login-password').fill(password)
  await page.getByTestId('login-submit').click()
}

async function kpis(page: Page) {
  await expect(page.getByTestId('report-kpis')).toBeVisible()
  const text = async (id: string) => (await page.getByTestId(id).innerText()).replace(/\s+/g, ' ')
  return Promise.all(['kpi-net-pnl', 'kpi-return', 'kpi-win-rate', 'kpi-drawdown', 'kpi-consecutive-sl', 'kpi-trades'].map(text))
}

function watchErrors(page: Page): string[] {
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  return errors
}

test('the cloud asks everyone to sign in, and says nothing about which part was wrong', async ({ page }) => {
  await page.goto(`${CLOUD}/`)
  await expect(page.getByTestId('login-form')).toBeVisible()
  await expect(page.getByTestId('login-submit')).toBeDisabled()
  await page.screenshot({ path: `${M7}/cloud-login-1440x900-dark.png` })

  await signIn(page, INVESTOR, 'not-the-password')
  await expect(page.getByTestId('login-error')).toHaveText('帳號或密碼不正確。')
  await signIn(page, { username: 'nobody-here', password: 'whatever-password' })
  await expect(page.getByTestId('login-error')).toHaveText('帳號或密碼不正確。')

  await signIn(page, INVESTOR)
  await expect(page.getByTestId('signed-in-user')).toHaveText(INVESTOR.username)
  await expect(page.getByText('還沒有上傳的報表')).toBeVisible()
  // The desktop program's pages do not exist here.
  await expect(page.getByRole('link', { name: '策略' })).toHaveCount(0)
  await page.goto(`${CLOUD}/strategy`)
  await expect(page).toHaveURL(`${CLOUD}/`)

  await page.getByTestId('sign-out').click()
  await expect(page.getByTestId('login-form')).toBeVisible()
  await page.reload()
  await expect(page.getByTestId('login-form')).toBeVisible()
})

test('the desktop links to the cloud with an account and keeps no password', async ({ page }) => {
  await page.goto('/settings')
  await expect(page.getByTestId('cloud-link-form')).toBeVisible()
  // The address is already set; another one is typed only on request.
  await expect(page.getByTestId('cloud-url-fixed')).toHaveText('tactovyn-reports.onrender.com')
  await page.getByTestId('cloud-url-change').click()
  await page.getByTestId('cloud-url').fill('example.com')
  await page.getByTestId('cloud-username').fill(INVESTOR.username)
  await page.getByTestId('cloud-password').fill(INVESTOR.password)
  await page.getByTestId('cloud-link-submit').click()
  await expect(page.getByTestId('cloud-link-error')).toContainText('https://')

  await page.getByTestId('cloud-url').fill(CLOUD)
  await page.getByTestId('cloud-password').fill('not-the-password')
  await page.getByTestId('cloud-link-submit').click()
  await expect(page.getByTestId('cloud-link-error')).toHaveText('帳號或密碼不正確。')

  await page.getByTestId('cloud-password').fill(INVESTOR.password)
  await page.getByTestId('cloud-link-submit').click()
  await expect(page.getByTestId('cloud-linked')).toContainText(`已連結 127.0.0.1:8011 · 帳號 ${INVESTOR.username}`)
  await page.getByTestId('cloud-linked').scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${M7}/desktop-cloud-linked-1440x900-dark.png` })

  const link = (await (await page.request.get('/api/v1/cloud/link')).json()) as Record<string, unknown>
  expect(Object.keys(link).sort()).toEqual(['linked', 'linked_at_utc_ms', 'url', 'username'])
  await page.reload()
  await expect(page.getByTestId('cloud-linked')).toBeVisible()
})

test('a finished backtest is uploaded from its report page', async ({ page }) => {
  const errors = watchErrors(page)
  uploaded = await createSession(page, AUTO)
  expect((await page.request.post(`/api/v1/sessions/${uploaded.id}/run`)).status()).toBe(202)
  await expect
    .poll(async () => ((await (await page.request.get(`/api/v1/sessions/${uploaded.id}/job`)).json()) as { session: { state: string } }).session.state, { timeout: 60_000 })
    .toBe('COMPLETED')

  await page.goto(`/sessions/${uploaded.id}/report`)
  await expect(page.getByTestId('report-upload')).toBeVisible()
  await expect(page.getByTestId('report-upload-status')).toHaveCount(0)
  await page.getByTestId('report-upload').click()
  await expect(page.getByTestId('report-upload-status')).toContainText('已上傳到後台')
  await page.screenshot({ path: `${M7}/desktop-report-uploaded-1440x900-dark.png` })
  await page.reload()
  await expect(page.getByTestId('report-upload-status')).toContainText('已上傳到後台')
  expect(errors).toEqual([])
})

test('the cloud shows the uploaded report with the same numbers, read only', async ({ page, context }) => {
  const errors = watchErrors(page)
  const desktop = await context.newPage()
  await desktop.goto(`/sessions/${uploaded.id}/report`)
  const expected = await kpis(desktop)
  expect(expected[5]).not.toContain('已完成交易 0') // not a comparison of two empty reports
  await desktop.getByTestId('report-tab-rr').click()
  await expect(desktop.getByTestId('rr-target-row').first()).toBeVisible()
  const expectedTargets = await desktop.getByTestId('rr-target-row').allInnerTexts()
  await desktop.getByTestId('report-tab-trades').click()
  const expectedTrades = await desktop.getByTestId('report-trade-row').count()

  await page.goto(`${CLOUD}/`)
  await signIn(page, INVESTOR)
  const row = page.getByTestId('cloud-report-row')
  await expect(row).toHaveCount(1)
  await expect(row).toContainText(AUTO.name)
  await expect(row).toContainText('2025-03-10 – 2025-03-21')
  await expect(row).toContainText('合成資料')
  await expect(page.getByTestId('cloud-report-owner')).toHaveCount(0) // an investor sees no owner column
  const listed = (await page.getByTestId('cloud-report-return').innerText()).trim()
  expect(expected[1]).toContain(listed)
  await page.screenshot({ path: `${M7}/cloud-reports-1440x900-dark.png` })

  await row.click()
  expect(await kpis(page)).toEqual(expected)
  await expect(page.getByTestId('report-title')).toHaveText(AUTO.name)
  await expect(page.getByTestId('report-uploaded')).toContainText(`由 ${INVESTOR.username} 的桌面版`)
  await expect(page.getByTestId('report-open-chart')).toHaveCount(0)
  await expect(page.getByTestId('report-upload')).toHaveCount(0)
  await expect(page.getByTestId('comparable-empty')).toHaveCount(0)
  await page.waitForTimeout(600)
  await page.screenshot({ path: `${M7}/cloud-report-overview-1440x900-dark.png` })

  await page.getByTestId('report-tab-rr').click()
  await expect(page.getByTestId('rr-fixed-grid')).toContainText('0.5R 到 10R，每 0.5R，觸及率門檻 50%')
  await expect(page.getByTestId('rr-apply')).toBeHidden()
  expect(await page.getByTestId('rr-target-row').allInnerTexts()).toEqual(expectedTargets)
  await page.getByTestId('rr-cohort-trades').click()
  await expect(page.getByTestId('rr-cohort-text')).toContainText('實際成交')
  await expect(page.getByTestId('rr-error')).toHaveCount(0)
  await page.screenshot({ path: `${M7}/cloud-report-rr-1440x900-dark.png` })
  const [rrCsv] = await Promise.all([page.waitForEvent('download'), page.getByTestId('rr-csv').click()])
  expect(rrCsv.suggestedFilename()).toMatch(/^tactovyn-rr-trades-.+\.csv$/)

  await page.getByTestId('report-tab-trades').click()
  await expect(page.getByTestId('report-trade-row')).toHaveCount(expectedTrades)
  await expect(page.getByTestId('trade-note')).toHaveCount(0) // notes cannot be edited here
  await expect(page.getByTestId('trade-note-text').first()).toBeVisible()
  const before = page.url()
  await page.getByTestId('report-trade-row').first().click() // there is no chart to go to
  expect(page.url()).toBe(before)
  const [tradesCsv] = await Promise.all([page.waitForEvent('download'), page.getByTestId('report-csv').click()])
  expect(tradesCsv.suggestedFilename()).toMatch(/^tactovyn-trades-.+\.csv$/)

  await page.getByTestId('report-tab-signals').click()
  await expect(page.getByTestId('signal-row').first()).toBeVisible()
  expect(errors).toEqual([])
})

test('another investor sees nothing, an administrator sees whose report it is', async ({ page }) => {
  await page.goto(`${CLOUD}/`)
  await signIn(page, INVESTOR)
  await page.getByTestId('cloud-report-row').click()
  const reportUrl = page.url()
  await page.getByTestId('sign-out').click()

  await signIn(page, OTHER)
  await expect(page.getByText('還沒有上傳的報表')).toBeVisible()
  await page.goto(reportUrl)
  await expect(page.getByText('找不到這份報表')).toBeVisible()
  await page.getByText('回到報表列表').click()
  await page.getByTestId('sign-out').click()

  // A link opened before signing in leads to that report after signing in.
  await page.goto(reportUrl)
  await signIn(page, ADMIN)
  await expect(page.getByTestId('report-title')).toHaveText(AUTO.name)
  await page.getByRole('link', { name: '報表列表' }).click()
  await expect(page.getByTestId('cloud-report-owner')).toHaveText(INVESTOR.username)
  await page.getByTestId('cloud-filter-owner').selectOption(INVESTOR.username)
  await expect(page.getByTestId('cloud-report-row')).toHaveCount(1)
  await page.getByTestId('cloud-filter-mode').selectOption('MANUAL')
  await expect(page.getByText('沒有符合條件的報表')).toBeVisible()
  await page.getByRole('button', { name: '清除篩選' }).click()
  await page.getByTestId('theme-toggle').click()
  await page.waitForTimeout(400)
  await page.screenshot({ path: `${M7}/cloud-reports-admin-1440x900-light.png` })
  await page.getByTestId('theme-toggle').click()
})

test('a changed backtest is marked as newer than its cloud copy until uploaded again', async ({ page }) => {
  const manual = await createSession(page, { name: '雲端上傳檢查 人工', start_date: '2025-03-24', end_date: '2025-03-28' })
  const advance = async (revision: number) =>
    page.request.post(`/api/v1/sessions/${manual.id}/advance`, {
      data: { command_id: crypto.randomUUID(), expected_revision: revision, unit: '1D', count: 1, timeframes: ['1H'] },
    })
  const first = (await (await advance(0)).json()) as { session: { revision: number } }
  await page.goto(`/sessions/${manual.id}/report`)
  await page.getByTestId('report-upload').click()
  await expect(page.getByTestId('report-upload-status')).toContainText('已上傳到後台')

  expect((await advance(first.session.revision)).status()).toBe(200)
  await page.reload()
  await expect(page.getByTestId('report-upload-status')).toContainText('之後回測有變動，可重新上傳')
  await page.getByTestId('report-upload').click()
  await expect(page.getByTestId('report-upload-status')).toContainText('已上傳到後台')

  const cloud = await page.context().newPage()
  await cloud.goto(`${CLOUD}/`)
  await signIn(cloud, INVESTOR)
  await expect(cloud.getByTestId('cloud-report-row')).toHaveCount(2) // replaced, not added twice
  await cloud.getByTestId('cloud-filter-mode').selectOption('MANUAL')
  await expect(cloud.getByTestId('cloud-report-row')).toContainText('進行中')
  await cloud.getByTestId('cloud-report-row').click()
  await expect(cloud.getByTestId('report-provisional')).toContainText('上傳者繼續回放並重新上傳後會改變')
})

test('a report can be removed from the cloud without touching the desktop', async ({ page }) => {
  await page.goto(`${CLOUD}/`)
  await signIn(page, INVESTOR)
  await page.getByTestId('cloud-filter-mode').selectOption('MANUAL')
  await page.getByTestId('cloud-report-delete').click()
  await expect(page.getByRole('dialog')).toContainText('上傳者電腦上的回測不受影響')
  await page.getByRole('button', { name: '取消' }).click()
  await expect(page.getByTestId('cloud-report-row')).toHaveCount(1)
  await page.getByTestId('cloud-report-delete').click()
  await page.getByRole('button', { name: '刪除' }).click()
  await expect(page.getByText('沒有符合條件的報表')).toBeVisible()
  await page.getByRole('button', { name: '清除篩選' }).click()
  await expect(page.getByTestId('cloud-reports-count')).toHaveText('共 1 份')
  expect((await page.request.get('/api/v1/sessions')).status()).toBe(200) // desktop untouched
})

test('changing the password signs the desktop out until it is linked again', async ({ page }) => {
  await page.goto(`${CLOUD}/settings`)
  await signIn(page, INVESTOR)
  await expect(page.getByTestId('account-username')).toContainText(`${INVESTOR.username} · 投資人`)
  await page.getByTestId('password-current').fill(INVESTOR.password)
  await page.getByTestId('password-new').fill(NEW_PASSWORD)
  await page.getByTestId('password-again').fill('something-else-entirely')
  await expect(page.getByText('兩次輸入的新密碼不一致。')).toBeVisible()
  await expect(page.getByTestId('password-submit')).toBeDisabled()
  await page.screenshot({ path: `${M7}/cloud-account-1440x900-dark.png` })
  await page.getByTestId('password-again').fill(NEW_PASSWORD)
  await page.getByTestId('password-current').fill('not-the-password')
  await page.getByTestId('password-submit').click()
  await expect(page.getByTestId('password-error')).toHaveText('目前的密碼不正確。')
  await page.getByTestId('password-current').fill(INVESTOR.password)
  await page.getByTestId('password-submit').click()
  await expect(page.getByTestId('password-done')).toBeVisible()

  // This browser stays signed in; the old password no longer works.
  await page.getByRole('link', { name: '報表' }).click()
  await expect(page.getByTestId('cloud-report-row')).toHaveCount(1)
  await page.getByTestId('sign-out').click()
  await signIn(page, INVESTOR)
  await expect(page.getByTestId('login-error')).toBeVisible()
  await signIn(page, INVESTOR, NEW_PASSWORD)
  await expect(page.getByTestId('cloud-report-row')).toHaveCount(1)

  // The desktop's token ended with the old password.
  const desktop = await page.context().newPage()
  await desktop.goto(`/sessions/${uploaded.id}/report`)
  await desktop.getByTestId('report-upload').click()
  await expect(desktop.getByTestId('report-upload-error')).toContainText('請到「設定」頁重新連結')
  await desktop.goto('/settings')
  await desktop.getByTestId('cloud-unlink').click()
  await expect(desktop.getByTestId('cloud-link-form')).toBeVisible()
  await desktop.goto(`/sessions/${uploaded.id}/report`)
  await expect(desktop.getByTestId('report-link-cloud')).toHaveAttribute('href', '/settings')
})

test('the cloud pages fit a small laptop screen', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 })
  await page.goto(`${CLOUD}/`)
  await signIn(page, ADMIN)
  await expect(page.getByTestId('cloud-reports-table')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)).toBe(false)
  await page.screenshot({ path: `${M7}/cloud-reports-admin-1024x768-dark.png` })
  await page.getByTestId('cloud-report-row').click()
  await expect(page.getByTestId('report-kpis')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)).toBe(false)
  await page.waitForTimeout(600)
  await page.screenshot({ path: `${M7}/cloud-report-overview-1024x768-dark.png` })
})
