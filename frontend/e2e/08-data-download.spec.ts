import { expect, test, type Page } from '@playwright/test'
import { SHOTS } from './helpers'

test.use({ viewport: { width: 1440, height: 900 } })

const M7 = `${SHOTS}/../m7`

// These tests never reach Exness: the download endpoint is answered here. The real
// download path is covered by the backend tests (with a local archive) and was run once
// by hand against the real host; see docs/ACCEPTANCE.md.
const job = (over: Record<string, unknown>) => ({
  id: 'job-1',
  symbol: 'XAUUSD',
  first_month: '2025-01',
  last_month: '2025-03',
  dataset_id: 'exness-xauusd-202501-202503',
  state: 'RUNNING',
  phase: 'DOWNLOADING',
  month: '2025-02',
  month_index: 2,
  months: 3,
  bytes_done: 30 * 1024 * 1024,
  bytes_total: 60 * 1024 * 1024,
  error: null,
  started_at: '2025-04-02T00:00:00Z',
  finished_at: null,
  ...over,
})

async function answer(page: Page, download: unknown) {
  await page.unroute('**/api/v1/data/download')
  await page.route('**/api/v1/data/download', (route) =>
    route.fulfill({ json: { available: true, max_months: 6, download } }),
  )
}

test('the download form checks the months before anything is sent', async ({ page }) => {
  await page.goto('/settings')
  const panel = page.getByTestId('data-download')
  await expect(panel).toHaveAttribute('data-state', 'NONE')
  await expect(page.getByTestId('download-start')).toBeEnabled()
  const now = new Date()
  const thisMonth = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`
  await page.getByTestId('download-last').fill(thisMonth)
  await expect(page.getByTestId('download-form-error')).toContainText('上個月')
  await expect(page.getByTestId('download-start')).toBeDisabled()
  await page.getByTestId('download-first').fill('2020-01')
  await page.getByTestId('download-last').fill('2020-12')
  await expect(page.getByTestId('download-form-error')).toContainText('最多下載 6 個月')
  await page.getByTestId('download-last').fill('2019-12')
  await expect(page.getByTestId('download-form-error')).toContainText('不能晚於')
  await page.getByTestId('download-last').fill('2020-03')
  await expect(page.getByTestId('download-form-error')).toHaveCount(0)
  await expect(page.getByTestId('download-start')).toBeEnabled()
})

test('a download shows measured progress, then its result', async ({ page }) => {
  await answer(page, job({}))
  await page.goto('/settings')
  const progress = page.getByTestId('download-progress')
  await expect(progress).toContainText('下載 2025-02（第 2／3 個月，30.0／60.0 MB）')
  await expect(progress).toContainText('50%')
  await expect(page.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '50')
  await expect(page.getByTestId('download-start')).toBeDisabled()
  await expect(page.getByTestId('download-symbol')).toBeDisabled()
  await page.screenshot({ path: `${M7}/download-running-1440x900-dark.png` })

  await answer(page, job({ phase: 'IMPORTING', month_index: 3, month: '2025-03' }))
  await expect(progress).toContainText('正在檢查與匯入')
  await expect(page.getByRole('progressbar')).not.toHaveAttribute('aria-valuenow')

  await answer(page, job({ state: 'COMPLETED', phase: 'IMPORTING', finished_at: '2025-04-02T00:03:00Z' }))
  await expect(page.getByTestId('download-done')).toContainText('XAUUSD 2025-01 至 2025-03 已下載並匯入')
  await expect(progress).toHaveCount(0)
  await expect(page.getByTestId('download-start')).toBeEnabled()
})

test('a failed download says why, and a refused request is explained', async ({ page }) => {
  await answer(page, job({ state: 'FAILED', error: 'Exness 沒有 XAUUSD 2025-03 的資料檔。' }))
  await page.goto('/settings')
  await expect(page.getByTestId('download-failed')).toContainText('Exness 沒有 XAUUSD 2025-03 的資料檔')
  await expect(page.getByTestId('download-progress')).toHaveCount(0)

  await page.unroute('**/api/v1/data/download')
  await page.route('**/api/v1/data/download', (route) =>
    route.request().method() === 'POST'
      ? route.fulfill({ status: 409, json: { code: 'DATASET_EXISTS', message: '這段期間的資料已經下載過了。' } })
      : route.fulfill({ json: { available: true, max_months: 6, download: null } }),
  )
  await page.reload()
  await page.getByTestId('download-first').fill('2025-01')
  await page.getByTestId('download-last').fill('2025-01')
  await page.getByTestId('download-start').click()
  await expect(page.getByTestId('download-start-error')).toContainText('已經下載過了')
})

test('the report service shows no download form', async ({ page }) => {
  await page.route('**/api/v1/data/download', (route) =>
    route.fulfill({ json: { available: false, max_months: 6, download: null } }),
  )
  await page.goto('/settings')
  await expect(page.getByTestId('datasets-table')).toBeVisible()
  await expect(page.getByTestId('data-download')).toHaveCount(0)
})
