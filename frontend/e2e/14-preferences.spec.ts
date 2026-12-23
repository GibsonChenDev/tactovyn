import { expect, type Browser, type Page } from '@playwright/test'
import { clickAt, chartsReady, openWorkspace, pickTool } from './helpers'
import { test } from './test'

const SHOTS = '../docs/screenshots/preferences'

/** The colour behind a chart; the chart's own canvas is transparent. */
async function paintedBackground(page: Page, chartId = 'anchor'): Promise<string> {
  return page.getByTestId(`canvas-${chartId}`).evaluate((el) => getComputedStyle(el).backgroundColor)
}

/** A browser that remembers nothing, as the desktop window after the program was closed. */
async function reopened(browser: Browser, path: string): Promise<Page> {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  const page = await context.newPage()
  await page.goto(path)
  await chartsReady(page)
  return page
}

const saved = async (page: Page) =>
  ((await (await page.request.get('/api/v1/preferences')).json()) as { values: Record<string, string> }).values

test.use({ viewport: { width: 1440, height: 900 } })

test('the chart background is chosen in a dialog and applies to both charts at once', async ({ page }) => {
  await openWorkspace(page)
  const candles = (await page.getByTestId('candles-mono').boundingBox())!
  const box = (await page.getByTestId('chart-bg-open').boundingBox())!
  expect(box.x).toBeGreaterThan(candles.x + candles.width)

  await page.getByTestId('chart-bg-open').click()
  await page.screenshot({ path: `${SHOTS}/dialog-1440x900-dark.png` })
  await page.getByTestId('chart-bg-ffffff').click()
  await expect(page.getByTestId('chart-bg-ffffff')).toHaveAttribute('aria-checked', 'true')
  expect(await paintedBackground(page, 'anchor')).toBe('rgb(255, 255, 255)')
  expect(await paintedBackground(page, 'confirm')).toBe('rgb(255, 255, 255)')

  // A typed code, then nonsense, which changes nothing.
  await page.getByTestId('chart-bg-hex').fill('#0F1F33')
  await expect.poll(() => paintedBackground(page)).toBe('rgb(15, 31, 51)')
  await page.getByTestId('chart-bg-hex').fill('#zzz')
  await expect(page.getByText('請輸入六位色碼')).toBeVisible()
  await page.getByTestId('chart-bg-hex').blur()
  await expect(page.getByTestId('chart-bg-hex')).toHaveValue('#0F1F33')

  await page.getByTestId('chart-bg-picker').fill('#fdf6e3')
  await expect.poll(() => paintedBackground(page)).toBe('rgb(253, 246, 227)')

  await page.getByTestId('chart-bg-reset').click()
  expect(await paintedBackground(page)).toBe('rgb(11, 14, 20)')
  await page.keyboard.press('Escape')
  await expect(page.getByTestId('chart-bg-dialog')).toHaveCount(0)
})

test('everything the user prefers is still there after the program is closed and opened', async ({ page, browser }) => {
  const session = await openWorkspace(page)
  await page.getByTestId('chart-bg-open').click()
  await page.getByTestId('chart-bg-ffffff').click()
  await page.getByRole('button', { name: '完成' }).click()
  await page.getByTestId('candles-mono').click()
  await page.getByTestId('toggle-london').click()
  await page.getByTestId('replay-speed').selectOption('5')
  await page.getByTestId('replay-unit').selectOption('1H')

  // Fibonacci levels, and the colour last used for a line.
  const chart = page.getByTestId('chart-anchor')
  await pickTool(page, 'fibRetracement')
  await clickAt(page, chart, 0.3, 0.3)
  await clickAt(page, chart, 0.6, 0.7)
  await page.getByTestId('fib-open-settings').click()
  await page.getByTestId('fib-level-0.705').click()
  await page.getByTestId('fib-extend-right').click()
  await page.getByRole('button', { name: '完成' }).click()
  await page.screenshot({ path: `${SHOTS}/white-background-1440x900-dark.png` })
  await expect.poll(async () => JSON.parse((await saved(page))['tactovyn.fib'] ?? '{}').extendRight).toBe(true)
  await page.context().close()

  const again = await reopened(browser, `/sessions/${session.id}`)
  expect(await paintedBackground(again)).toBe('rgb(255, 255, 255)')
  await expect(again.getByTestId('candles-mono')).toHaveAttribute('aria-checked', 'true')
  await expect(again.getByTestId('toggle-london')).toHaveAttribute('aria-pressed', 'false')
  await expect(again.getByTestId('toggle-newyork')).toHaveAttribute('aria-pressed', 'true')
  await expect(again.getByTestId('replay-speed')).toHaveValue('5')
  await expect(again.getByTestId('replay-unit')).toHaveValue('1H')
  const fib = JSON.parse((await saved(again))['tactovyn.fib']!)
  expect(fib.levels).toContain(0.705)
  await again.getByTestId('theme-toggle').click()
  await expect.poll(async () => (await saved(again))['tactovyn.theme']).toBe('light')
  await again.context().close()

  const third = await reopened(browser, `/sessions/${session.id}`)
  await expect(third.locator('html')).toHaveAttribute('data-theme', 'light')
  await third.context().close()
})

test('the toolbar still fits at 1280 px, and settings offer the same choice', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 })
  await openWorkspace(page)
  const button = (await page.getByTestId('chart-bg-open').boundingBox())!
  const ticket = (await page.getByTestId('toggle-ticket').boundingBox())!
  expect(button.x + button.width).toBeLessThanOrEqual(ticket.x)
  expect(ticket.x + ticket.width).toBeLessThanOrEqual(1280)
  await page.screenshot({ path: `${SHOTS}/toolbar-1280x720-dark.png` })
  await page.goto('/settings')
  await page.getByTestId('chart-bg-open').click()
  await page.getByTestId('chart-bg-131722').click()
  await expect.poll(async () => (await saved(page))['tactovyn.chartBackground']).toBe('#131722')
})
