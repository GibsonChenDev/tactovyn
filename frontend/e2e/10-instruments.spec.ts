import { expect, type Page } from '@playwright/test'
import { SHOTS } from './helpers'
import { test } from './test'

test.use({ viewport: { width: 1440, height: 900 } })

const OUT = `${SHOTS}/../instruments`
const IDLE = { available: true, downloading: null, importing: null, queued: [], failed: [], finished: [], added: [] }

/** Pretend months can be downloaded: the form then works on Exness months by date. Nothing
 * here reaches Exness; no backtest is created on a month that would have to be fetched. */
async function withDownloads(page: Page) {
  await page.route('**/api/v1/data/download', (route) => route.fulfill({ json: IDLE }))
}

async function openDialog(page: Page) {
  await page.goto('/')
  await page.getByTestId('new-backtest').or(page.getByTestId('empty-new-backtest')).first().click()
  await expect(page.getByTestId('new-backtest-dialog')).toBeVisible()
}

async function choose(page: Page, symbol: string) {
  await page.getByTestId('form-symbol').click()
  await page.getByTestId(`form-symbol-${symbol}`).click()
  await expect(page.getByTestId('form-symbol')).toHaveAttribute('data-value', symbol)
}

test('the symbol list is grouped by kind and says what each symbol is', async ({ page }) => {
  await withDownloads(page)
  await openDialog(page)
  await expect(page.getByTestId('form-symbol').getByTestId('symbol-category')).toHaveText('外匯')
  await page.getByTestId('form-symbol').click()
  const list = page.getByTestId('symbol-list')
  await expect(list.getByRole('group')).toHaveCount(4)
  await expect(page.getByTestId('symbol-group-CRYPTO')).toContainText('虛擬貨幣')
  await expect(page.getByTestId('symbol-group-CRYPTO').getByRole('option')).toHaveText([/BTCUSD/, /ETHUSD/, /XRPUSD/, /LTCUSD/, /SOLUSD/])
  await expect(page.getByTestId('symbol-group-FUTURES')).toContainText('期貨')
  await expect(page.getByTestId('symbol-group-FUTURES').getByRole('option')).toHaveText([/USTEC/, /US500/, /USOIL/])
  // Every row says from when it can be backtested; the one with a hole says so.
  await expect(page.getByTestId('symbol-data-BTCUSD')).toHaveText('2017-10 起')
  await expect(page.getByTestId('symbol-data-ETHUSD')).toHaveText('2019-08 起')
  await expect(page.getByTestId('symbol-data-SOLUSD')).toHaveText('2021-10 起，缺 2024-08 至 2025-09')
  await page.screenshot({ path: `${OUT}/01-symbol-list.png` })

  // Arrow keys move through the list; Enter chooses.
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('Enter')
  await expect(page.getByTestId('form-symbol')).toHaveAttribute('data-value', 'BTCUSD')
  await expect(page.getByTestId('form-symbol').getByTestId('symbol-category')).toHaveText('虛擬貨幣')
  await page.getByTestId('form-advanced').click()
  await expect(page.getByTestId('form-sl-pips')).toHaveValue('5000')

  await choose(page, 'USTEC')
  await expect(page.getByTestId('form-symbol').getByTestId('symbol-category')).toHaveText('期貨')
  await expect(page.getByTestId('form-coverage')).toContainText('USTEC 可回測 2019-09-02 至')
  await expect(page.getByTestId('form-data-hole')).toHaveCount(0)
  await page.screenshot({ path: `${OUT}/02-futures-chosen.png` })
})

test('dates Exness has no data for cannot be chosen, and the bar shows where they are', async ({ page }) => {
  await withDownloads(page)
  await openDialog(page)
  await choose(page, 'SOLUSD')
  await expect(page.getByTestId('form-coverage')).toContainText('SOLUSD 可回測 2021-10-02 至 2024-07-31、2025-10-02 至')
  await expect(page.getByTestId('form-data-hole')).toContainText('Exness 沒有 2024-08 至 2025-09 的 SOLUSD 資料')
  await expect(page.getByTestId('timeline-available')).toHaveCount(2)
  await expect(page.getByTestId('timeline-period')).toHaveAttribute('data-invalid', 'false')
  await expect(page.getByTestId('form-submit')).toBeEnabled()
  await page.screenshot({ path: `${OUT}/03-hole-shown.png` })

  // In the hole.
  await page.getByTestId('form-start').fill('2025-01-06')
  await page.getByTestId('form-end').fill('2025-01-17')
  await expect(page.getByTestId('new-backtest-dialog')).toContainText('SOLUSD 在 2024-08-01 至 2025-10-01 沒有資料，起日請選在這段期間以外。')
  await expect(page.getByTestId('timeline-period')).toHaveAttribute('data-invalid', 'true')
  await expect(page.getByTestId('form-submit')).toBeDisabled()
  await expect(page.getByTestId('form-months')).toHaveCount(0)
  await page.screenshot({ path: `${OUT}/04-date-in-hole.png` })

  // Across the hole.
  await page.getByTestId('form-start').fill('2024-07-01')
  await page.getByTestId('form-end').fill('2025-10-20')
  await expect(page.getByTestId('new-backtest-dialog')).toContainText('這段期間跨過 2024-08-01 至 2025-10-01 沒有資料的日子')
  await expect(page.getByTestId('form-submit')).toBeDisabled()

  // Just after the hole: allowed, and the warm-up does not reach back into it.
  await page.getByTestId('form-start').fill('2025-10-06')
  await page.getByTestId('form-end').fill('2025-10-17')
  await expect(page.getByTestId('form-submit')).toBeEnabled()
  await expect(page.getByTestId('form-months')).toContainText('會使用 2025-10 共 1 個月的資料')

  // Dates a symbol does not have move to its latest two weeks when it is chosen.
  await choose(page, 'EURUSD')
  await page.getByTestId('form-start').fill('2016-03-07')
  await page.getByTestId('form-end').fill('2016-03-18')
  await expect(page.getByTestId('form-submit')).toBeEnabled()
  await choose(page, 'ETHUSD')
  await expect(page.getByTestId('form-start')).not.toHaveValue('2016-03-07')
  await expect(page.getByTestId('form-submit')).toBeEnabled()
  await expect(page.getByTestId('form-start')).toHaveAttribute('min', '2019-08-02')
})

test('without downloads only symbols with data on this computer can be chosen', async ({ page }) => {
  await openDialog(page)
  await page.getByTestId('form-symbol').click()
  await expect(page.getByTestId('form-symbol-BTCUSD')).toBeDisabled()
  await expect(page.getByTestId('symbol-data-BTCUSD')).toHaveText('這台電腦沒有資料')
  await expect(page.getByTestId('form-symbol-XAUUSD')).toBeEnabled()
  await expect(page.getByTestId('symbol-data-XAUUSD')).toHaveText('已匯入 1 份資料')
})

test('the settings page downloads only months a symbol has', async ({ page }) => {
  await withDownloads(page)
  await page.goto('/settings')
  await page.getByTestId('download-symbol').selectOption('SOLUSD')
  await expect(page.getByTestId('download-availability')).toContainText('SOLUSD 的 Exness 資料：2021-10 起，缺 2024-08 至 2025-09')
  await page.getByTestId('download-first').fill('2024-06')
  await page.getByTestId('download-last').fill('2025-11')
  await expect(page.getByTestId('download-start')).toHaveText('下載 4 個月')
  await expect(page.getByTestId('download-availability')).toContainText('有 14 個月沒有資料，會略過')
  await page.getByTestId('download-first').fill('2024-09')
  await page.getByTestId('download-last').fill('2025-08')
  await expect(page.getByTestId('download-form-error')).toContainText('SOLUSD 在這段期間沒有資料')
  await expect(page.getByTestId('download-start')).toBeDisabled()
  await expect(page.getByTestId('instruments-table')).toContainText('虛擬貨幣')
  await expect(page.getByTestId('instruments-table')).toContainText('期貨')
  await page.getByTestId('instruments-table').scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${OUT}/05-settings.png` })
})
