import { expect } from '@playwright/test'
import { chartsReady, createSession, expectNoPageOverflow, PAGE_DATA, SHOTS, VIEWPORTS, XAUUSD_DATASET } from './helpers'
import { test } from './test'

test.use({ viewport: { width: 1440, height: 900 } })

const rows = (page: import('@playwright/test').Page) => page.getByTestId('session-row')

test.describe.serial('backtests: create, list, copy', () => {
  test('first run: empty list, create a manual backtest with the defaults', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByText('還沒有回測紀錄')).toBeVisible()
    await page.screenshot({ path: `${SHOTS}/backtests-empty-1440x900-dark.png` })

    await page.getByTestId('empty-new-backtest').click()
    const dialog = page.getByTestId('new-backtest-dialog')
    await expect(dialog).toBeVisible()
    // Defaults need no input: manual, EURUSD, the latest two weeks of data, 1H / 30m.
    await expect(page.getByTestId('mode-MANUAL')).toHaveAttribute('aria-checked', 'true')
    await expect(page.getByTestId('form-symbol')).toHaveAttribute('data-value', 'EURUSD')
    await expect(page.getByTestId('form-start')).toHaveValue('2025-03-19')
    await expect(page.getByTestId('form-end')).toHaveValue('2025-04-01')
    await expect(page.getByTestId('form-coverage')).toContainText('可用資料 2025-03-03 至 2025-04-01')
    await expect(page.getByTestId('form-coverage')).toContainText('合成資料')
    await expect(page.getByTestId('form-anchor')).toHaveValue('1H')
    await expect(page.getByTestId('form-confirm')).toHaveValue('30m')
    await expect(dialog).toContainText('未校準')
    await expect(dialog).toContainText('不會送出任何真實交易')
    await page.screenshot({ path: `${SHOTS}/new-manual-1440x900-dark.png` })

    await page.getByTestId('form-submit').click()
    await expect(page.getByTestId('workspace')).toBeVisible()
    await chartsReady(page)
    await expect(page.getByTestId('session-name')).toContainText('EURUSD')
    await expect(page.getByTestId('session-mode')).toHaveText('人工回放')
    await expect(page.getByTestId('session-strategy')).toHaveText('MTF Structure CHoCH v0.1.0')
    await expect(page.getByTestId('provisional-badge')).toBeVisible()
    await expect(page.getByTestId('synthetic-badge')).toBeVisible()
    await expect(page.getByTestId('replay-position')).toContainText('2025-03-19 00:00')
    await expect(page.getByTestId('replay-state')).toHaveText('尚未開始')
    await expect(page.getByTestId('replay-play')).toBeEnabled()

    await page.getByTestId('back-to-list').click()
    await expect(rows(page)).toHaveCount(1)
    await expect(rows(page).first()).toContainText('2025-03-19 – 2025-04-01')
    await expect(rows(page).first()).toContainText('尚未開始')
    await expect(rows(page).first()).toContainText('—') // no realised return yet
  })

  test('the form validates as you type and never submits invalid settings', async ({ page }) => {
    await page.goto('/')
    await page.getByTestId('new-backtest').click()
    const submit = page.getByTestId('form-submit')
    await expect(submit).toBeEnabled()

    await page.getByTestId('form-end').fill('2025-03-10')
    await expect(page.getByText('迄日不能早於起日。')).toBeVisible()
    await expect(submit).toBeDisabled()
    await page.getByTestId('form-end').fill('2025-03-28')
    await expect(submit).toBeEnabled()

    await page.getByTestId('form-start').fill('2025-02-01')
    await expect(page.getByText('起日需在 2025-03-03 至 2025-04-01 之間。')).toBeVisible()
    // Starting on the first day of data leaves no history for warm-up: warned, not blocked.
    await page.getByTestId('form-start').fill('2025-03-03')
    await expect(page.getByTestId('form-warning-WARMUP_MAY_BE_SHORT')).toBeVisible()
    await expect(submit).toBeEnabled()
    await page.getByTestId('form-start').fill('2025-03-19')
    await expect(page.getByTestId('form-warning-WARMUP_MAY_BE_SHORT')).toBeHidden()

    // The confirmation timeframe is always below the anchor.
    await page.getByTestId('form-anchor').selectOption('15m')
    await expect(page.getByTestId('form-confirm')).toHaveValue('5m')
    await expect(page.getByTestId('form-confirm').locator('option')).toHaveText(['1m', '5m'])
    await page.getByTestId('form-anchor').selectOption('1H')

    // An invalid advanced value opens the section so the error cannot be missed.
    await page.getByTestId('form-advanced').click()
    await page.getByTestId('form-risk').fill('150')
    await expect(page.getByText('請輸入 0 到 100 之間的百分比。')).toBeVisible()
    await expect(submit).toBeDisabled()
    await page.getByTestId('form-advanced').click() // try to collapse: stays open while invalid
    await expect(page.getByTestId('form-risk')).toBeVisible()
    await page.getByTestId('form-risk').fill('1.5')
    await expect(submit).toBeEnabled()

    await page.keyboard.press('Escape')
    await expect(page.getByTestId('new-backtest-dialog')).toBeHidden()
    await expect(rows(page)).toHaveCount(1) // nothing was created
  })

  test('a click beside the dialog keeps it and what was typed; 取消 closes it', async ({ page }) => {
    await page.goto('/')
    await page.getByRole('button', { name: '新增回測' }).first().click()
    const dialog = page.getByTestId('new-backtest-dialog')
    await expect(dialog).toBeVisible()
    const name = dialog.getByTestId('form-start')
    await name.fill('2025-03-20')
    await page.mouse.click(8, 8)
    await page.mouse.click(8, 400)
    await expect(dialog).toBeVisible()
    await expect(name).toHaveValue('2025-03-20')
    await dialog.getByRole('button', { name: '取消' }).click()
    await expect(dialog).toBeHidden()
  })

  test('auto backtest on gold: SL and TP rules are shown up front', async ({ page }) => {
    await page.goto('/')
    await page.getByTestId('new-backtest').click()
    await page.getByTestId('mode-AUTO').click()
    await page.getByTestId('form-symbol').click()
    await page.getByTestId('form-symbol-XAUUSD').click()
    await expect(page.getByTestId('form-sl-pips')).toHaveValue('500')
    await expect(page.getByTestId('form-tp-rr')).toHaveValue('2')
    await page.getByTestId('form-sl-mode').selectOption('STRUCTURE')
    await expect(page.getByTestId('form-sl-buffer')).toHaveValue('0')
    await page.getByTestId('form-sl-mode').selectOption('FIXED_PIPS')
    await page.screenshot({ path: `${SHOTS}/new-auto-1440x900-dark.png` })
    await page.getByTestId('form-submit').click()

    await expect(page.getByTestId('session-mode')).toHaveText('自動回測')
    await expect(page.getByTestId('auto-run')).toHaveAttribute('data-state', 'NONE')
    await expect(page.getByTestId('auto-run')).toContainText('尚未執行')
    await chartsReady(page)
    const id = await page.getByTestId('workspace').getAttribute('data-session-id')
    const saved = await (await page.request.get(`/api/v1/sessions/${id}`)).json()
    expect(saved.config.dataset_id).toBe(XAUUSD_DATASET)
    expect(saved.config.execution).toEqual({ sl_mode: 'FIXED_PIPS', sl_pips: '500', sl_buffer_pips: '0', tp_rr: '2' })
    expect(saved.config.account).toEqual({ initial_balance: '10000', risk_pct: '3', leverage: 100 })
  })

  test('search, filters and copying settings into a new backtest', async ({ page }) => {
    await page.goto('/')
    await expect(rows(page)).toHaveCount(2)
    await page.getByTestId('filter-symbol').selectOption('XAUUSD')
    await expect(rows(page)).toHaveCount(1)
    await expect(page.getByTestId('sessions-count')).toHaveText('顯示 1／2 筆')
    await page.getByTestId('filter-mode').selectOption('MANUAL')
    await expect(page.getByText('沒有符合條件的回測')).toBeVisible()
    await page.getByRole('button', { name: '清除篩選' }).click()
    await expect(rows(page)).toHaveCount(2)
    await page.getByTestId('filter-text').fill('xauusd')
    await expect(rows(page)).toHaveCount(1)
    await page.getByTestId('filter-text').fill('')
    await page.getByTestId('filter-date').fill('2025-04-01')
    await expect(rows(page)).toHaveCount(2)
    await page.getByTestId('filter-date').fill('2025-03-10')
    await expect(rows(page)).toHaveCount(0)
    await page.getByRole('button', { name: '清除篩選' }).click()

    // Copy the gold auto run: the form opens with its settings and creates a separate record.
    await rows(page).filter({ hasText: 'XAUUSD' }).getByTestId('copy-session').click()
    await expect(page.getByTestId('new-backtest-dialog')).toContainText('已帶入')
    await expect(page.getByTestId('mode-AUTO')).toHaveAttribute('aria-checked', 'true')
    await expect(page.getByTestId('form-symbol')).toHaveAttribute('data-value', 'XAUUSD')
    await expect(page.getByTestId('form-sl-pips')).toHaveValue('500')
    await page.getByTestId('form-tp-rr').fill('3')
    await page.getByTestId('form-advanced').click()
    await page.getByTestId('form-name').fill('黃金 3R 對照')
    await page.getByTestId('form-submit').click()
    await expect(page.getByTestId('session-name')).toHaveText('黃金 3R 對照')
    await page.getByTestId('back-to-list').click()
    await expect(rows(page)).toHaveCount(3)
    await expect(rows(page).first()).toContainText('黃金 3R 對照') // newest first
    await page.screenshot({ path: `${SHOTS}/backtests-1440x900-dark.png` })
  })

  test('a lost response does not create a duplicate when the form is sent again', async ({ page }) => {
    await page.goto('/')
    await expect(rows(page)).toHaveCount(3)
    await page.getByTestId('new-backtest').click()
    // The server handles the request, but the browser never sees the answer.
    await page.route('**/api/v1/sessions', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback()
      await route.fetch()
      await route.abort()
    })
    await page.getByTestId('form-submit').click()
    await expect(page.getByTestId('form-submit-error')).toContainText('可以直接再試一次')
    await expect(page.getByTestId('form-start')).toHaveValue('2025-03-19') // form kept
    await page.unroute('**/api/v1/sessions')
    await page.getByTestId('form-submit').click()
    await expect(page.getByTestId('workspace')).toBeVisible()
    await page.getByTestId('back-to-list').click()
    await expect(rows(page)).toHaveCount(4) // one more, not two
  })

  test('deleting a backtest asks first, then removes it for good', async ({ page }) => {
    await page.goto('/')
    await expect(rows(page)).toHaveCount(4)
    const name = (await rows(page).first().locator('td').first().innerText()).split('\n')[0] as string
    await rows(page).first().getByTestId('delete-session').click()
    const confirm = page.getByRole('dialog')
    await expect(confirm).toContainText(name)
    await expect(confirm).toContainText('無法復原')
    await expect(confirm).toContainText('後台的那一份不會被刪除')
    await page.screenshot({ path: `${SHOTS}/delete-confirm-1440x900-dark.png` })
    // Changing one's mind keeps everything.
    await confirm.getByRole('button', { name: '取消' }).click()
    await expect(rows(page)).toHaveCount(4)

    await rows(page).first().getByTestId('delete-session').click()
    await page.getByRole('dialog').getByRole('button', { name: '刪除' }).click()
    await expect(rows(page)).toHaveCount(3)
    await expect(page.getByTestId('sessions-count')).toHaveText('共 3 筆')
    await page.reload()
    await expect(rows(page)).toHaveCount(3) // gone on the server, not only on the page
  })
})

test('list shows a recoverable error when its data cannot be loaded', async ({ page }) => {
  await page.route(PAGE_DATA, (route) => route.abort())
  await page.goto('/')
  await expect(page.getByText('無法載入回測紀錄')).toBeVisible()
  await page.unroute(PAGE_DATA)
  await page.getByRole('button', { name: '重試' }).click()
  await expect(page.getByTestId('new-backtest')).toBeEnabled()
})

test('the program says so when its service is unreachable, and recovers', async ({ page }) => {
  await page.route('**/api/v1/**', (route) => route.abort())
  await page.goto('/')
  await expect(page.getByText('無法連線到 Tactovyn')).toBeVisible({ timeout: 15_000 })
  await page.unroute('**/api/v1/**')
  await page.getByRole('button', { name: '重試' }).click()
  await expect(page.getByTestId('new-backtest')).toBeEnabled()
})

test('an unknown or foreign session id says so and offers the way back', async ({ page }) => {
  await page.goto('/sessions/does-not-exist')
  await expect(page.getByText('找不到這個回測')).toBeVisible()
  await page.getByRole('link', { name: '回到回測列表' }).click()
  await expect(page.getByRole('heading', { name: '回測' })).toBeVisible()
})

test('strategy page states the provisional status, the original wording and the rules', async ({ page }) => {
  await page.goto('/strategy')
  await expect(page.getByTestId('strategy-card')).toHaveCount(2)
  const card = page.getByTestId('strategy-card').filter({ has: page.getByRole('heading', { name: 'MTF Structure CHoCH' }) })
  await expect(card.getByTestId('provisional-badge')).toBeVisible()
  await expect(card).toContainText('底底高，突破前低，突破前高')
  await expect(card).toContainText('做多候選')
  await expect(card).toContainText('做空候選')
  await expect(card.getByTestId('strategy-not-ready')).toHaveCount(0) // the detection runs since M4
  const smc = page.getByTestId('strategy-card').filter({ has: page.getByRole('heading', { name: 'SMC_v1', exact: true }) })
  await expect(smc.getByTestId('provisional-badge')).toBeVisible()
  await expect(smc).toContainText('高點與低點必須交替')
  await expect(smc).toContainText('不預知未來')
  await expect(smc.getByTestId('strategy-not-ready')).toHaveCount(0)
  await page.screenshot({ path: `${SHOTS}/strategy-1440x900-dark.png`, fullPage: true })
})

test('settings: theme and candle colours persist; data and instrument specs are listed', async ({ page }) => {
  await page.goto('/settings')
  await expect(page.getByTestId('datasets-table')).toContainText('EURUSD')
  await expect(page.getByTestId('datasets-table')).toContainText('合成資料（非真實行情）')
  await expect(page.getByTestId('instruments-table')).toContainText('未核對')
  await page.screenshot({ path: `${SHOTS}/settings-1440x900-dark.png`, fullPage: true })
  await page.getByTestId('theme-light').click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await page.getByTestId('candles-mono').click()
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await expect(page.getByTestId('candles-mono')).toHaveAttribute('aria-checked', 'true')
  await page.screenshot({ path: `${SHOTS}/settings-1440x900-light.png`, fullPage: true })
})

test.describe('list and form at each viewport', () => {
  for (const [width, height] of VIEWPORTS) {
    for (const theme of ['dark', 'light'] as const) {
      test(`${width}x${height} ${theme}: list and dialog fit`, async ({ page }) => {
        await page.setViewportSize({ width, height })
        await page.addInitScript((t) => localStorage.setItem('tactovyn.theme', t), theme)
        await createSession(page)
        await page.goto('/')
        await expect(rows(page).first()).toBeVisible()
        await expectNoPageOverflow(page)
        await page.screenshot({ path: `${SHOTS}/backtests-${width}x${height}-${theme}.png` })
        await page.getByTestId('new-backtest').click()
        await page.getByTestId('form-advanced').click()
        const dialog = page.getByTestId('new-backtest-dialog')
        const box = (await dialog.boundingBox())!
        expect(box.x).toBeGreaterThanOrEqual(0)
        expect(box.y).toBeGreaterThanOrEqual(0)
        expect(box.x + box.width).toBeLessThanOrEqual(width)
        expect(box.y + box.height).toBeLessThanOrEqual(height)
        await expect(page.getByTestId('form-submit')).toBeInViewport() // actions stay reachable
        await page.screenshot({ path: `${SHOTS}/new-advanced-${width}x${height}-${theme}.png` })
      })
    }
  }
})
