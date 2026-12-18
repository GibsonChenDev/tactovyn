import { expect, test, type Locator, type Page } from '@playwright/test'

const SHOTS = '../docs/screenshots/m0'

async function openWorkspace(page: Page) {
  await page.goto('/')
  await expect(page.getByTestId('chart-anchor')).toHaveAttribute('data-status', 'ready')
  await expect(page.getByTestId('chart-confirm')).toHaveAttribute('data-status', 'ready')
}

/** Click at a fractional position inside a chart. */
async function clickAt(page: Page, chart: Locator, fx: number, fy: number) {
  const box = (await chart.boundingBox())!
  const x = box.x + box.width * fx
  const y = box.y + box.height * fy
  await page.mouse.move(x, y, { steps: 4 })
  await page.mouse.click(x, y)
}

const drawingCount = (page: Page) => page.getByRole('navigation', { name: '繪圖工具' })

test.describe('workspace prototype', () => {
  test.use({ viewport: { width: 1440, height: 900 } })

  test('loads both charts with the synthetic dataset clearly labelled', async ({ page }) => {
    await openWorkspace(page)
    await expect(page.getByTestId('synthetic-badge')).toBeVisible()
    await expect(page.getByTestId('dataset-label')).toContainText('SYNTHETIC EURUSD')
    await expect(page.getByTestId('tf-anchor-1H')).toHaveAttribute('aria-checked', 'true')
    await expect(page.getByTestId('tf-confirm-30m')).toHaveAttribute('aria-checked', 'true')
  })

  test('all eight timeframes load on each chart without changing the other', async ({ page }) => {
    await openWorkspace(page)
    for (const tf of ['1m', '5m', '15m', '30m', '4H', '1D', '1W', '1H']) {
      await page.getByTestId(`tf-anchor-${tf}`).click()
      await expect(page.getByTestId('chart-anchor')).toHaveAttribute('data-status', 'ready')
      await expect(page.getByTestId(`tf-anchor-${tf}`)).toHaveAttribute('aria-checked', 'true')
    }
    await expect(page.getByTestId('tf-confirm-30m')).toHaveAttribute('aria-checked', 'true')
  })

  test('scrolling left pages older bars from the API', async ({ page }) => {
    await openWorkspace(page)
    await page.getByTestId('tf-anchor-1m').click()
    await expect(page.getByTestId('chart-anchor')).toHaveAttribute('data-status', 'ready')
    const older = page.waitForRequest((r) => r.url().includes('/poc/bars') && r.url().includes('before='))
    const box = (await page.getByTestId('chart-anchor').boundingBox())!
    for (let i = 0; i < 24; i++) {
      await page.mouse.move(box.x + 100, box.y + 200)
      await page.mouse.down()
      await page.mouse.move(box.x + box.width - 80, box.y + 200, { steps: 6 })
      await page.mouse.up()
    }
    expect((await older).url()).toContain('timeframe=1m')
  })

  test('drawing tools: draw, select, delete, undo, redo, hide, clear', async ({ page }) => {
    await openWorkspace(page)
    const anchor = page.getByTestId('chart-anchor')
    const confirm = page.getByTestId('chart-confirm')
    const rail = drawingCount(page)

    await page.getByTestId('tool-fibRetracement').click()
    await expect(page.getByTestId('tool-fibRetracement')).toHaveAttribute('aria-pressed', 'true')
    await clickAt(page, anchor, 0.55, 0.82)
    await clickAt(page, anchor, 0.38, 0.2)
    await expect(rail).toHaveAttribute('data-drawing-count', '1')
    // The tool returns to the cursor after one drawing.
    await expect(page.getByTestId('tool-cursor')).toHaveAttribute('aria-pressed', 'true')

    await page.keyboard.press('m')
    await clickAt(page, confirm, 0.2, 0.85)
    await clickAt(page, confirm, 0.5, 0.25)
    await page.keyboard.press('r')
    await clickAt(page, confirm, 0.62, 0.45)
    await clickAt(page, confirm, 0.78, 0.7)
    await page.getByTestId('tool-fibExtension').click()
    await clickAt(page, confirm, 0.14, 0.9)
    await clickAt(page, confirm, 0.3, 0.5)
    await clickAt(page, confirm, 0.36, 0.62)
    await page.keyboard.press('t')
    await clickAt(page, anchor, 0.1, 0.5)
    await clickAt(page, anchor, 0.3, 0.3)
    await page.keyboard.press('h')
    await clickAt(page, anchor, 0.7, 0.6)
    await expect(rail).toHaveAttribute('data-drawing-count', '6')
    await page.screenshot({ path: `${SHOTS}/workspace-drawings-1440x900-dark.png` })

    // Escape cancels an armed tool without creating anything.
    await page.keyboard.press('v')
    await expect(page.getByTestId('tool-vline')).toHaveAttribute('aria-pressed', 'true')
    await page.keyboard.press('Escape')
    await expect(page.getByTestId('tool-cursor')).toHaveAttribute('aria-pressed', 'true')
    await expect(rail).toHaveAttribute('data-drawing-count', '6')

    // Select the horizontal line by clicking it, then delete with the keyboard.
    // The drawing just made stays selected; clicking empty chart space deselects it.
    await clickAt(page, anchor, 0.9, 0.95)
    await expect(page.getByTestId('delete-selected')).toBeDisabled()
    await clickAt(page, anchor, 0.2, 0.6)
    await expect(page.getByTestId('delete-selected')).toBeEnabled()
    await page.keyboard.press('Delete')
    await expect(rail).toHaveAttribute('data-drawing-count', '5')

    await page.getByTestId('undo').click()
    await expect(rail).toHaveAttribute('data-drawing-count', '6')
    await page.keyboard.press('Control+z')
    await expect(rail).toHaveAttribute('data-drawing-count', '5')
    await page.getByTestId('redo').click()
    await expect(rail).toHaveAttribute('data-drawing-count', '6')

    await page.getByTestId('toggle-drawings').click()
    await expect(page.getByTestId('toggle-drawings')).toHaveAttribute('aria-pressed', 'true')
    await page.getByTestId('toggle-drawings').click()

    // Clear asks first; cancel keeps everything, confirm removes, undo restores.
    await page.getByTestId('clear-drawings').click()
    await page.getByRole('button', { name: '取消' }).click()
    await expect(rail).toHaveAttribute('data-drawing-count', '6')
    await page.getByTestId('clear-drawings').click()
    await page.getByRole('button', { name: '清除' }).click()
    await expect(rail).toHaveAttribute('data-drawing-count', '0')
    await page.keyboard.press('Control+z')
    await expect(rail).toHaveAttribute('data-drawing-count', '6')
  })

  test('drawings survive a timeframe change and stay with their symbol', async ({ page }) => {
    await openWorkspace(page)
    const anchor = page.getByTestId('chart-anchor')
    await page.keyboard.press('t')
    await clickAt(page, anchor, 0.2, 0.5)
    await clickAt(page, anchor, 0.5, 0.3)
    await expect(drawingCount(page)).toHaveAttribute('data-drawing-count', '1')
    await page.getByTestId('tf-anchor-15m').click()
    await expect(anchor).toHaveAttribute('data-status', 'ready')
    await page.getByTestId('symbol-XAUUSD').click()
    await expect(anchor).toHaveAttribute('data-status', 'ready')
    await expect(page.getByTestId('dataset-label')).toContainText('SYNTHETIC XAUUSD')
    await expect(drawingCount(page)).toHaveAttribute('data-drawing-count', '1')
  })

  test('session and layer toggles, maximise and theme', async ({ page }) => {
    await openWorkspace(page)
    for (const id of ['toggle-london', 'toggle-newyork', 'toggle-sync']) {
      await expect(page.getByTestId(id)).toHaveAttribute('aria-pressed', 'true')
      await page.getByTestId(id).click()
      await expect(page.getByTestId(id)).toHaveAttribute('aria-pressed', 'false')
      await page.getByTestId(id).click()
    }
    await page.getByTestId('toggle-markers').click()
    await expect(page.getByTestId('toggle-markers')).toHaveAttribute('aria-pressed', 'true')

    await page.getByTestId('maximize-anchor').click()
    await expect(page.getByTestId('pane-confirm')).toBeHidden()
    await page.getByTestId('maximize-anchor').click()
    await expect(page.getByTestId('pane-confirm')).toBeVisible()

    // Candle colour scheme: colour by default, black-and-white on request, remembered.
    await expect(page.getByTestId('candles-color')).toHaveAttribute('aria-checked', 'true')
    await page.getByTestId('candles-mono').click()
    await expect(page.getByTestId('candles-mono')).toHaveAttribute('aria-checked', 'true')
    await page.screenshot({ path: `${SHOTS}/workspace-mono-1440x900-dark.png` })

    await page.getByTestId('theme-toggle').click()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
    await page.screenshot({ path: `${SHOTS}/workspace-mono-1440x900-light.png` })
    await page.reload()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light') // persisted
    await expect(page.getByTestId('candles-mono')).toHaveAttribute('aria-checked', 'true')
  })

  test('shows a recoverable error when the API is unreachable', async ({ page }) => {
    await page.route('**/api/v1/**', (route) => route.abort())
    await page.goto('/')
    await expect(page.getByText('無法載入資料')).toBeVisible()
    await page.screenshot({ path: `${SHOTS}/workspace-error-1440x900-dark.png` })
    await page.unroute('**/api/v1/**')
    await page.getByRole('button', { name: '重試' }).click()
    await expect(page.getByTestId('chart-anchor')).toHaveAttribute('data-status', 'ready')
  })

  test('shows the chart error state and recovers when bars fail to load', async ({ page }) => {
    await page.route('**/api/v1/poc/bars**', (route) => route.abort())
    await page.goto('/')
    await expect(page.getByTestId('chart-anchor')).toHaveAttribute('data-status', 'error')
    await page.unroute('**/api/v1/poc/bars**')
    await page.getByTestId('pane-anchor').getByRole('button', { name: '重新載入' }).click()
    await expect(page.getByTestId('chart-anchor')).toHaveAttribute('data-status', 'ready')
  })
})

test.describe('viewport screenshots', () => {
  for (const [width, height] of [
    [1440, 900],
    [1280, 720],
    [1024, 768],
  ] as const) {
    for (const theme of ['dark', 'light'] as const) {
      test(`${width}x${height} ${theme}: no page overflow`, async ({ page }) => {
        await page.setViewportSize({ width, height })
        await page.addInitScript((t) => localStorage.setItem('tactovyn.theme', t), theme)
        await openWorkspace(page)
        await page.getByTestId('toggle-markers').click()
        const box = (await page.getByTestId('chart-anchor').boundingBox())!
        await page.mouse.move(box.x + box.width * 0.6, box.y + box.height * 0.4, { steps: 3 })
        await page.waitForTimeout(300)
        const overflow = await page.evaluate(() => ({
          x: document.documentElement.scrollWidth > window.innerWidth,
          y: document.documentElement.scrollHeight > window.innerHeight,
        }))
        expect(overflow).toEqual({ x: false, y: false })
        await page.screenshot({ path: `${SHOTS}/workspace-${width}x${height}-${theme}.png` })
      })
    }
  }

  test('1024 wide shows one chart at a time with a switch', async ({ page }) => {
    await page.setViewportSize({ width: 1024, height: 768 })
    await openWorkspace(page)
    await expect(page.getByTestId('pane-anchor')).toBeVisible()
    await expect(page.getByTestId('pane-confirm')).toBeHidden()
    await page.getByRole('radio', { name: '次週期' }).click()
    await expect(page.getByTestId('pane-confirm')).toBeVisible()
    await expect(page.getByTestId('pane-anchor')).toBeHidden()
  })
})
