import { expect, type Page } from '@playwright/test'
import { SHOTS } from './helpers'
import { test } from './test'

test.use({ viewport: { width: 1440, height: 900 } })

const M7 = `${SHOTS}/../m7`

// These tests never reach Exness: the download endpoint is answered here. The real
// download path is covered by the backend tests (with a local archive) and was run by hand
// against the real host; see docs/ACCEPTANCE.md.
const IDLE = { available: true, downloading: null, importing: null, queued: [], failed: [], finished: [], added: [] }
const month = (m: string) => ({ symbol: 'XAUUSD', month: m })

async function answer(page: Page, status: Record<string, unknown>) {
  await page.unroute('**/api/v1/data/download')
  await page.route('**/api/v1/data/download', (route) => route.fulfill({ json: { ...IDLE, ...status } }))
}

test('the download form checks the months before anything is sent, with no month limit', async ({ page }) => {
  await answer(page, {})
  await page.goto('/settings')
  const panel = page.getByTestId('data-download')
  await expect(panel).toHaveAttribute('data-state', 'IDLE')
  await expect(page.getByTestId('download-start')).toBeEnabled()
  const now = new Date()
  const thisMonth = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`
  await page.getByTestId('download-last').fill(thisMonth)
  await expect(page.getByTestId('download-form-error')).toContainText('上個月')
  await expect(page.getByTestId('download-start')).toBeDisabled()
  await page.getByTestId('download-first').fill('2020-01')
  await page.getByTestId('download-last').fill('2022-12')
  await expect(page.getByTestId('download-form-error')).toHaveCount(0)
  await expect(page.getByTestId('download-start')).toHaveText('下載 36 個月')
  await page.getByTestId('download-last').fill('2019-12')
  await expect(page.getByTestId('download-form-error')).toContainText('不能晚於')
  await page.getByTestId('download-last').fill('2020-03')
  await expect(page.getByTestId('download-form-error')).toHaveCount(0)
  await expect(page.getByTestId('download-start')).toBeEnabled()
})

test('the queue shows the month downloading, the one importing and what waits', async ({ page }) => {
  await answer(page, {
    downloading: { ...month('2025-02'), phase: 'DOWNLOADING', bytes_done: 30 * 1024 * 1024, bytes_total: 60 * 1024 * 1024 },
    importing: { ...month('2025-01'), phase: 'IMPORTING', bytes_done: 0, bytes_total: null },
    queued: [month('2025-01'), month('2025-02'), month('2025-03'), month('2025-04')],
  })
  await page.goto('/settings')
  const progress = page.getByTestId('download-progress')
  await expect(progress).toContainText('XAUUSD 2025-02：下載中（30.0／60.0 MB）')
  await expect(progress).toContainText('50%')
  await expect(progress).toContainText('XAUUSD 2025-01：檢查並轉成回測用的格式')
  await expect(page.getByTestId('download-queue')).toContainText('另有 2 個月排隊中')
  // More months can be queued while others are on their way.
  await expect(page.getByTestId('download-start')).toBeEnabled()
  await page.screenshot({ path: `${M7}/download-running-1440x900-dark.png` })

  await answer(page, { finished: [month('2025-01'), month('2025-02'), month('2025-03'), month('2025-04')] })
  await expect(page.getByTestId('download-done')).toContainText('已下載並匯入到 XAUUSD 2025-04')
  await expect(progress).toHaveCount(0)
})

test('a failed month says why, and a refused request is explained', async ({ page }) => {
  await answer(page, { failed: [{ ...month('2025-03'), error: 'Exness 沒有 XAUUSD 2025-03 的資料檔。' }] })
  await page.goto('/settings')
  await expect(page.getByTestId('download-failed')).toContainText('XAUUSD 2025-03 沒有完成：Exness 沒有 XAUUSD 2025-03 的資料檔')
  await expect(page.getByTestId('download-progress')).toHaveCount(0)

  await page.unroute('**/api/v1/data/download')
  await page.route('**/api/v1/data/download', (route) =>
    route.request().method() === 'POST'
      ? route.fulfill({ status: 409, json: { code: 'DATASET_EXISTS', message: '這段期間的資料都已經下載過了。' } })
      : route.fulfill({ json: IDLE }),
  )
  await page.reload()
  await page.getByTestId('download-first').fill('2025-01')
  await page.getByTestId('download-last').fill('2025-01')
  await page.getByTestId('download-start').click()
  await expect(page.getByTestId('download-start-error')).toContainText('已經下載過了')
})

test('the report service shows no download form', async ({ page }) => {
  await page.route('**/api/v1/data/download', (route) => route.fulfill({ json: { ...IDLE, available: false } }))
  await page.goto('/settings')
  await expect(page.getByTestId('datasets-table')).toBeVisible()
  await expect(page.getByTestId('data-download')).toHaveCount(0)
})
