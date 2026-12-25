import { expect, type Page } from '@playwright/test'
import { clickAt, createSession, pickTool, expectNoPageOverflow, openWorkspace, PAGE_DATA, SHOTS, VIEWPORTS } from './helpers'
import { test } from './test'

const rail = (page: Page) => page.getByRole('navigation', { name: '繪圖工具' })
const saved = (page: Page) => expect(page.getByTestId('drawing-save')).toHaveAttribute('data-state', 'saved')

test.describe('workspace', () => {
  test.use({ viewport: { width: 1440, height: 900 } })

  test('opens on the strategy timeframes with the data source clearly labelled', async ({ page }) => {
    await openWorkspace(page)
    await expect(page.getByTestId('synthetic-badge')).toBeVisible()
    await expect(page.getByTestId('dataset-label')).toContainText('SYNTHETIC EURUSD')
    await expect(page.getByTestId('tf-anchor-1H')).toHaveAttribute('aria-checked', 'true')
    await expect(page.getByTestId('tf-confirm-30m')).toHaveAttribute('aria-checked', 'true')
    await expect(page.getByTestId('strategy-tf-anchor')).toHaveText('策略主週期 1H')
    await expect(page.getByTestId('strategy-tf-confirm')).toHaveText('策略次週期 30m')
  })

  test('a session with other strategy timeframes opens on those', async ({ page }) => {
    await openWorkspace(page, { anchor_timeframe: '4H', confirm_timeframe: '15m' })
    await expect(page.getByTestId('tf-anchor-4H')).toHaveAttribute('aria-checked', 'true')
    await expect(page.getByTestId('tf-confirm-15m')).toHaveAttribute('aria-checked', 'true')
    await expect(page.getByTestId('strategy-tf-anchor')).toHaveText('策略主週期 4H')
  })

  test('all eight timeframes can be viewed; viewing never changes the strategy timeframe', async ({ page }) => {
    await openWorkspace(page)
    for (const tf of ['1m', '5m', '15m', '30m', '4H', '1D', '1W']) {
      await page.getByTestId(`tf-anchor-${tf}`).click()
      await expect(page.getByTestId('chart-anchor')).toHaveAttribute('data-status', 'ready')
      await expect(page.getByTestId(`tf-anchor-${tf}`)).toHaveAttribute('aria-checked', 'true')
      await expect(page.getByTestId('strategy-tf-anchor')).toHaveText('策略主週期 1H')
      await expect(page.getByTestId('viewing-other-anchor')).toContainText(`僅查看 ${tf}`)
    }
    await expect(page.getByTestId('tf-confirm-30m')).toHaveAttribute('aria-checked', 'true')
    await page.getByTestId('viewing-other-anchor').click() // one click back to the strategy timeframe
    await expect(page.getByTestId('tf-anchor-1H')).toHaveAttribute('aria-checked', 'true')
    await expect(page.getByTestId('viewing-other-anchor')).toBeHidden()
  })

  test('no bar after the replay position reaches the browser, on any timeframe or page', async ({ page }) => {
    const closes: number[] = []
    page.on('response', async (response) => {
      if (!response.url().includes('/bars') || !response.ok()) return
      const body = (await response.json()) as { bars: { close_utc_ms: number }[] }
      closes.push(...body.bars.map((b) => b.close_utc_ms))
    })
    const session = await openWorkspace(page)
    await page.getByTestId('tf-anchor-1m').click()
    await expect(page.getByTestId('chart-anchor')).toHaveAttribute('data-status', 'ready')
    // Dragging right pages older bars from the API.
    const older = page.waitForRequest((r) => r.url().includes('/bars') && r.url().includes('before='))
    const box = (await page.getByTestId('chart-anchor').boundingBox())!
    for (let i = 0; i < 24; i++) {
      await page.mouse.move(box.x + 100, box.y + 200)
      await page.mouse.down()
      await page.mouse.move(box.x + box.width - 80, box.y + 200, { steps: 6 })
      await page.mouse.up()
    }
    expect((await older).url()).toContain('timeframe=1m')
    for (const tf of ['4H', '1D', '1W']) {
      await page.getByTestId(`tf-confirm-${tf}`).click()
      await expect(page.getByTestId('chart-confirm')).toHaveAttribute('data-status', 'ready')
    }
    expect(closes.length).toBeGreaterThan(1000)
    expect(Math.max(...closes)).toBeLessThanOrEqual(session.cursor_utc_ms)
  })

  test('drawing tools: draw, select, delete, undo, redo, hide, clear', async ({ page }) => {
    await openWorkspace(page)
    const anchor = page.getByTestId('chart-anchor')
    const confirm = page.getByTestId('chart-confirm')

    await page.getByTestId('tool-fibRetracement').click()
    await expect(page.getByTestId('tool-fibRetracement')).toHaveAttribute('aria-pressed', 'true')
    await clickAt(page, anchor, 0.55, 0.82)
    await clickAt(page, anchor, 0.38, 0.2)
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '1')
    // The tool returns to the cursor after one drawing.
    await expect(page.getByTestId('tool-cursor')).toHaveAttribute('aria-pressed', 'true')

    await page.keyboard.press('m')
    await clickAt(page, confirm, 0.2, 0.85)
    await clickAt(page, confirm, 0.5, 0.25)
    await page.keyboard.press('r')
    await clickAt(page, confirm, 0.62, 0.45)
    await clickAt(page, confirm, 0.78, 0.7)
    await pickTool(page, 'fibExtension')
    await clickAt(page, confirm, 0.14, 0.9)
    await clickAt(page, confirm, 0.3, 0.5)
    await clickAt(page, confirm, 0.36, 0.62)
    await page.keyboard.press('t')
    await clickAt(page, anchor, 0.1, 0.5)
    await clickAt(page, anchor, 0.3, 0.3)
    await page.keyboard.press('h')
    await clickAt(page, anchor, 0.7, 0.6)
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '6')
    await page.screenshot({ path: `${SHOTS}/workspace-drawings-1440x900-dark.png` })

    // Escape cancels an armed tool without creating anything.
    await page.keyboard.press('v')
    await expect(page.getByTestId('tool-vline')).toHaveAttribute('aria-pressed', 'true')
    await page.keyboard.press('Escape')
    await expect(page.getByTestId('tool-cursor')).toHaveAttribute('aria-pressed', 'true')
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '6')

    // Select the horizontal line by clicking it, then delete with the keyboard.
    // The drawing just made stays selected; clicking empty chart space deselects it.
    await clickAt(page, anchor, 0.9, 0.95)
    await expect(page.getByTestId('delete-selected')).toBeDisabled()
    await clickAt(page, anchor, 0.2, 0.6)
    await expect(page.getByTestId('delete-selected')).toBeEnabled()
    await page.keyboard.press('Delete')
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '5')

    await page.getByTestId('undo').click()
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '6')
    await page.keyboard.press('Control+z')
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '5')
    await page.getByTestId('redo').click()
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '6')

    await page.getByTestId('toggle-drawings').click()
    await expect(page.getByTestId('toggle-drawings')).toHaveAttribute('aria-pressed', 'true')
    await page.getByTestId('toggle-drawings').click()

    // Clear asks first; cancel keeps everything, confirm removes, undo restores.
    await page.getByTestId('clear-drawings').click()
    await page.getByRole('button', { name: '取消' }).click()
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '6')
    await page.getByTestId('clear-drawings').click()
    await page.getByRole('button', { name: '清除' }).click()
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '0')
    await page.keyboard.press('Control+z')
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '6')
  })

  test('Fibonacci: toolbar and double-click open its settings; ratios and extension apply at once and are kept', async ({ page }) => {
    await openWorkspace(page)
    const anchor = page.getByTestId('chart-anchor')
    await page.getByTestId('tool-fibRetracement').click()
    await expect(page.getByTestId('tool-fibRetracement')).toHaveAttribute('aria-pressed', 'true')
    await clickAt(page, anchor, 0.55, 0.82)
    await clickAt(page, anchor, 0.38, 0.2)
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '1')

    // Selecting the drawing shows its toolbar; its gear opens the settings.
    const box = (await anchor.boundingBox())!
    await page.mouse.click(box.x + box.width * 0.9, box.y + box.height * 0.95)
    await expect(page.getByTestId('drawing-toolbar')).toBeHidden()
    // The 0.5 level runs between the two clicks, halfway up.
    await page.mouse.click(box.x + box.width * 0.47, box.y + box.height * 0.51)
    await expect(page.getByTestId('drawing-toolbar')).toHaveAttribute('data-overlay', 'tvFibRetracement')
    await page.screenshot({ path: `${SHOTS}/fib-toolbar-1440x900-dark.png` })
    await page.getByTestId('fib-open-settings').click()
    const dialog = page.getByTestId('fib-settings-dialog')
    await expect(dialog).toBeVisible()
    await expect(page.getByTestId('fib-level-0.618')).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByTestId('fib-level-1.618')).toHaveAttribute('aria-pressed', 'false')
    await expect(page.getByTestId('fib-extend-right')).toHaveAttribute('aria-pressed', 'false')
    await page.getByTestId('fib-level-1.618').click()
    await page.getByTestId('fib-level-0.236').click()
    await page.getByTestId('fib-level-0.705').click()
    await page.screenshot({ path: `${SHOTS}/fib-settings-1440x900-dark.png` })
    await page.getByRole('button', { name: '完成' }).click()
    await expect(dialog).toBeHidden()
    await page.mouse.click(box.x + box.width * 0.9, box.y + box.height * 0.95)
    await page.screenshot({ path: `${SHOTS}/fib-levels-1440x900-dark.png` })
    // Shortcuts work again once the dialog is closed.
    await page.keyboard.press('Escape')
    await expect(page.getByTestId('tool-cursor')).toHaveAttribute('aria-pressed', 'true')

    const stored = () => page.evaluate(() => JSON.parse(localStorage.getItem('tactovyn.fib') ?? 'null'))
    expect(await stored()).toEqual({ levels: [0, 0.382, 0.5, 0.618, 0.705, 0.786, 1, 1.618], extendRight: false })

    // Double-clicking the drawing opens the settings too; they survive a reload.
    await page.reload()
    await expect(anchor).toHaveAttribute('data-status', 'ready')
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '1')
    await page.mouse.dblclick(box.x + box.width * 0.47, box.y + box.height * 0.51)
    await expect(dialog).toBeVisible()
    await expect(page.getByTestId('fib-level-1.618')).toHaveAttribute('aria-pressed', 'true')
    await page.getByTestId('fib-extend-right').click()
    expect((await stored()).extendRight).toBe(true)
    await page.getByTestId('fib-reset').click()
    expect(await stored()).toEqual({ levels: [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1], extendRight: false })
    await page.getByRole('button', { name: '完成' }).click()

    // The toolbar's delete removes the drawing.
    await page.mouse.click(box.x + box.width * 0.47, box.y + box.height * 0.51)
    await page.getByTestId('drawing-delete').click()
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '0')
    await expect(page.getByTestId('drawing-toolbar')).toBeHidden()
  })

  test('overlapping drawings: a box drawn over others never hides them; only its edges select it', async ({ page }) => {
    await openWorkspace(page)
    const anchor = page.getByTestId('chart-anchor')
    const box = (await anchor.boundingBox())!
    const at = (fx: number, fy: number) => ({ x: box.x + box.width * fx, y: box.y + box.height * fy })

    // A Fibonacci first, then a larger rectangle and a measurement over it, both on top.
    await page.getByTestId('tool-fibRetracement').click()
    await expect(page.getByTestId('tool-fibRetracement')).toHaveAttribute('aria-pressed', 'true')
    await clickAt(page, anchor, 0.55, 0.82)
    await clickAt(page, anchor, 0.38, 0.2)
    await page.keyboard.press('r')
    await clickAt(page, anchor, 0.3, 0.12)
    await clickAt(page, anchor, 0.65, 0.9)
    await page.keyboard.press('m')
    await clickAt(page, anchor, 0.33, 0.15)
    await clickAt(page, anchor, 0.6, 0.86)
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '3')
    await clickAt(page, anchor, 0.9, 0.95)
    await expect(page.getByTestId('delete-selected')).toBeDisabled()

    // The Fibonacci's 0.5 level, inside both boxes, can still be picked — a few px off the line too.
    const mid = at(0.47, 0.51)
    await page.mouse.move(mid.x, mid.y + 3, { steps: 4 })
    await page.mouse.click(mid.x, mid.y + 3)
    await expect(page.getByTestId('drawing-toolbar')).toHaveAttribute('data-overlay', 'tvFibRetracement')
    await page.screenshot({ path: `${SHOTS}/overlap-select-1440x900-dark.png` })

    // Empty space inside the boxes selects nothing.
    await clickAt(page, anchor, 0.9, 0.95)
    await clickAt(page, anchor, 0.5, 0.7)
    await expect(page.getByTestId('delete-selected')).toBeDisabled()

    // The rectangle is picked by its edge and can be deleted; the others stay.
    await clickAt(page, anchor, 0.3, 0.6)
    await expect(page.getByTestId('delete-selected')).toBeEnabled()
    await expect(page.getByTestId('drawing-toolbar')).toHaveAttribute('data-overlay', 'tvRect')
    await page.keyboard.press('Delete')
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '2')
  })

  test('the positions panel can be dragged taller or shorter, is kept, and double-click restores it', async ({ page }) => {
    await openWorkspace(page)
    const body = page.getByTestId('panel-body')
    const handle = page.getByTestId('panel-resize')
    if (!(await body.isVisible())) await page.getByTestId('panel-toggle').click()
    const height = async () => (await body.boundingBox())!.height
    expect(Math.round(await height())).toBe(168)

    const box = (await handle.boundingBox())!
    const x = box.x + box.width / 2
    const y = box.y + box.height / 2
    await page.mouse.move(x, y)
    await page.mouse.down()
    await page.mouse.move(x, y - 150, { steps: 6 })
    await page.mouse.up()
    expect(Math.round(await height())).toBe(318)
    await expect(page.getByTestId('chart-anchor')).toHaveAttribute('data-status', 'ready')
    await page.screenshot({ path: `${SHOTS}/panel-resized-1440x900-dark.png` })

    // Never past the charts' minimum, never below three rows.
    await page.mouse.move(x, y - 150)
    await page.mouse.down()
    await page.mouse.move(x, 0, { steps: 6 })
    await page.mouse.up()
    const chartBox = (await page.getByTestId('chart-anchor').boundingBox())!
    expect(chartBox.height).toBeGreaterThan(150)
    const top = (await handle.boundingBox())!
    await page.mouse.move(x, top.y + 3)
    await page.mouse.down()
    await page.mouse.move(x, 2000, { steps: 6 })
    await page.mouse.up()
    expect(Math.round(await height())).toBe(96)

    // Arrow keys on the focused bar, kept after a reload.
    await handle.focus()
    await page.keyboard.press('ArrowUp')
    expect(Math.round(await height())).toBe(120)
    await page.reload()
    await expect(page.getByTestId('chart-anchor')).toHaveAttribute('data-status', 'ready')
    expect(Math.round(await height())).toBe(120)
    await handle.dblclick()
    expect(Math.round(await height())).toBe(168)
  })

  test('drawings are saved with their session and come back after a reload', async ({ page }) => {
    const session = await openWorkspace(page)
    const anchor = page.getByTestId('chart-anchor')
    await page.keyboard.press('t')
    await clickAt(page, anchor, 0.2, 0.5)
    await clickAt(page, anchor, 0.5, 0.3)
    await page.keyboard.press('h')
    await clickAt(page, anchor, 0.7, 0.7)
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '2')
    await saved(page)
    const stored = await (await page.request.get(`/api/v1/sessions/${session.id}/drawings`)).json()
    expect(stored.drawings).toHaveLength(2)

    // Still there after a timeframe change and after a full reload, at the same coordinates.
    await page.getByTestId('tf-anchor-15m').click()
    await expect(anchor).toHaveAttribute('data-status', 'ready')
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '2')
    await page.reload()
    await expect(anchor).toHaveAttribute('data-status', 'ready')
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '2')
    const reloaded = await (await page.request.get(`/api/v1/sessions/${session.id}/drawings`)).json()
    expect(reloaded).toEqual(stored)

    // Another session starts clean, and going back shows the first session's drawings again.
    const other = await createSession(page)
    await page.goto(`/sessions/${other.id}`)
    await expect(anchor).toHaveAttribute('data-status', 'ready')
    await saved(page)
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '0')
    await page.goto(`/sessions/${session.id}`)
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '2')
  })

  test('an edit made just before leaving is still saved', async ({ page }) => {
    const session = await openWorkspace(page)
    await saved(page)
    await page.keyboard.press('h')
    await clickAt(page, page.getByTestId('chart-anchor'), 0.6, 0.5)
    await page.getByTestId('back-to-list').click() // leaves inside the save delay
    await expect(page.getByRole('heading', { name: '回測' })).toBeVisible()
    await expect
      .poll(async () => (await (await page.request.get(`/api/v1/sessions/${session.id}/drawings`)).json()).drawings.length)
      .toBe(1)
  })

  test('a failed save is reported, keeps the drawing, and can be retried', async ({ page }) => {
    const session = await openWorkspace(page)
    await saved(page)
    await page.route('**/drawings', (route) => (route.request().method() === 'PUT' ? route.abort() : route.fallback()))
    await page.keyboard.press('h')
    await clickAt(page, page.getByTestId('chart-anchor'), 0.6, 0.5)
    await expect(page.getByTestId('drawing-save')).toHaveAttribute('data-state', 'save-error')
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '1')
    await page.unroute('**/drawings')
    await page.getByTestId('drawing-save').getByRole('button', { name: '重試' }).click()
    await saved(page)
    const stored = await (await page.request.get(`/api/v1/sessions/${session.id}/drawings`)).json()
    expect(stored.drawings).toHaveLength(1)
  })

  test('if drawings cannot be loaded, nothing is saved over them', async ({ page }) => {
    const session = await openWorkspace(page)
    await page.keyboard.press('h')
    await clickAt(page, page.getByTestId('chart-anchor'), 0.6, 0.5)
    await saved(page)

    let puts = 0
    await page.route('**/drawings', (route) => {
      if (route.request().method() === 'PUT') puts += 1
      return route.request().method() === 'GET' ? route.abort() : route.fallback()
    })
    await page.reload()
    await expect(page.getByTestId('drawing-save')).toHaveAttribute('data-state', 'load-error')
    await page.keyboard.press('h')
    await clickAt(page, page.getByTestId('chart-anchor'), 0.4, 0.3)
    await page.waitForTimeout(1200) // longer than the save delay
    expect(puts).toBe(0)
    const kept = await (await page.request.get(`/api/v1/sessions/${session.id}/drawings`)).json()
    expect(kept.drawings).toHaveLength(1)
    await page.unroute('**/drawings')
    await page.getByTestId('drawing-save').getByRole('button', { name: '重試' }).click()
    await saved(page)
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '1') // the stored drawing is back
  })

  test('session and layer toggles, maximise, candle colours and theme', async ({ page }) => {
    await openWorkspace(page)
    for (const id of ['toggle-london', 'toggle-newyork', 'toggle-sync']) {
      await expect(page.getByTestId(id)).toHaveAttribute('aria-pressed', 'true')
      await page.getByTestId(id).click()
      await expect(page.getByTestId(id)).toHaveAttribute('aria-pressed', 'false')
      await page.getByTestId(id).click()
    }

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

  test('data notices are listed in plain language', async ({ page }) => {
    // Starting on the first day of data leaves no warm-up history.
    await openWorkspace(page, { start_date: '2025-03-04', end_date: '2025-03-10' })
    await page.getByTestId('session-notices').click()
    await expect(page.getByText(/主週期 1H 在起日之前只有 \d+ 根 K 線（目標 100 根）/)).toBeVisible()
    await page.screenshot({ path: `${SHOTS}/workspace-notices-1440x900-dark.png` })
  })

  test('shows a recoverable error when the session cannot be loaded', async ({ page }) => {
    const session = await createSession(page)
    await page.route(PAGE_DATA, (route) => route.abort())
    await page.goto(`/sessions/${session.id}`)
    await expect(page.getByText('無法載入回測')).toBeVisible()
    await page.screenshot({ path: `${SHOTS}/workspace-error-1440x900-dark.png` })
    await page.unroute(PAGE_DATA)
    await page.getByRole('button', { name: '重試' }).click()
    await expect(page.getByTestId('chart-anchor')).toHaveAttribute('data-status', 'ready')
  })

  test('shows the chart error state and recovers when bars fail to load', async ({ page }) => {
    const session = await createSession(page)
    await page.route('**/bars**', (route) => route.abort())
    await page.goto(`/sessions/${session.id}`)
    await expect(page.getByTestId('chart-anchor')).toHaveAttribute('data-status', 'error')
    await page.unroute('**/bars**')
    await page.getByTestId('pane-anchor').getByRole('button', { name: '重新載入' }).click()
    await expect(page.getByTestId('chart-anchor')).toHaveAttribute('data-status', 'ready')
  })
})

test.describe('workspace at each viewport', () => {
  for (const [width, height] of VIEWPORTS) {
    for (const theme of ['dark', 'light'] as const) {
      test(`${width}x${height} ${theme}: no page overflow`, async ({ page }) => {
        await page.setViewportSize({ width, height })
        await page.addInitScript((t) => localStorage.setItem('tactovyn.theme', t), theme)
        await openWorkspace(page)
        const box = (await page.getByTestId('chart-anchor').boundingBox())!
        await page.mouse.move(box.x + box.width * 0.6, box.y + box.height * 0.4, { steps: 3 })
        await page.waitForTimeout(300)
        await expectNoPageOverflow(page)
        await page.screenshot({ path: `${SHOTS}/workspace-${width}x${height}-${theme}.png` })
      })
    }
  }

  test('1024 wide shows one chart at a time with a switch', async ({ page }) => {
    await page.setViewportSize({ width: 1024, height: 768 })
    await openWorkspace(page)
    await expect(page.getByTestId('pane-anchor')).toBeVisible()
    await expect(page.getByTestId('pane-confirm')).toBeHidden()
    await page.getByTestId('show-confirm').click()
    await expect(page.getByTestId('pane-confirm')).toBeVisible()
    await expect(page.getByTestId('pane-anchor')).toBeHidden()
  })
})

test.describe('changing the timeframe keeps the moment on screen', () => {
  test.use({ viewport: { width: 1440, height: 900 } })

  const MINUTE = 60_000
  const MINUTES: Record<string, number> = { '1m': 1, '5m': 5, '15m': 15, '30m': 30, '1H': 60, '4H': 240, '1D': 1440, '1W': 10080 }

  /** Open time of the bar in the middle of the chart, and of the last bar on screen. */
  const view = (page: Page) =>
    page.evaluate(() => {
      interface C {
        getVisibleRange: () => { from: number; to: number; realFrom: number; realTo: number }
        getDataList: () => { timestamp: number }[]
      }
      const chart = (window as unknown as { __tactovynCharts: Map<string, C> }).__tactovynCharts.get('anchor')!
      const bars = chart.getDataList()
      const { from, to, realFrom, realTo } = chart.getVisibleRange()
      const middle = Math.max(0, Math.min(bars.length - 1, Math.floor((realFrom + realTo - 1.5) / 2)))
      return { first: bars[from]!.timestamp, middle: bars[middle]!.timestamp, last: bars[Math.min(to, bars.length) - 1]!.timestamp, newest: bars.at(-1)!.timestamp }
    })
  const ready = (page: Page) => expect(page.getByTestId('chart-anchor')).toHaveAttribute('data-status', 'ready')
  const pick = async (page: Page, timeframe: string) => {
    const bars = page.waitForResponse((r) => r.url().includes('/bars') && r.url().includes(`timeframe=${timeframe}`))
    await page.getByTestId(`tf-anchor-${timeframe}`).click()
    await bars
    await ready(page)
  }
  /** Drag the left chart back in time. */
  const goBack = async (page: Page, times: number) => {
    const box = (await page.getByTestId('chart-anchor').boundingBox())!
    for (let i = 0; i < times; i++) {
      await page.mouse.move(box.x + 80, box.y + 300)
      await page.mouse.down()
      await page.mouse.move(box.x + box.width - 120, box.y + 300, { steps: 6 })
      await page.waitForTimeout(80) // no fling
      await page.mouse.up()
    }
  }

  test('on every timeframe, and back again', async ({ page }) => {
    const session = await openWorkspace(page)
    await goBack(page, 2)
    await page.waitForTimeout(400)
    const start = await view(page)
    expect(start.last).toBeLessThan(session.cursor_utc_ms - 3 * 86_400_000)
    const moment = start.middle + 30 * MINUTE
    for (const timeframe of ['5m', '1m', '15m', '30m', '4H', '1D', '1W', '5m', '1H']) {
      await pick(page, timeframe)
      const barMs = MINUTES[timeframe]! * MINUTE
      await expect
        .poll(async () => {
          const { first, last } = await view(page)
          return first <= moment && moment < last + barMs
        })
        .toBe(true)
      // On the smaller ones the newest bar is far away, so the moment is in the middle.
      if (barMs <= 60 * MINUTE) {
        await expect.poll(async () => Math.abs((await view(page)).middle + barMs / 2 - moment) / barMs).toBeLessThanOrEqual(2)
      }
    }
    // Back on the first timeframe, nothing has moved.
    expect((await view(page)).middle).toBe(start.middle)
  })

  test('two quick changes do not lose it', async ({ page }) => {
    await openWorkspace(page)
    await goBack(page, 2)
    await page.waitForTimeout(400)
    const moment = (await view(page)).middle + 30 * MINUTE
    await page.getByTestId('tf-anchor-4H').click()
    await page.getByTestId('tf-anchor-15m').click()
    await ready(page)
    await expect.poll(async () => Math.abs((await view(page)).middle - moment)).toBeLessThanOrEqual(30 * MINUTE)
  })

  test('a chart at the newest bar stays there, also after going back to it', async ({ page }) => {
    await openWorkspace(page)
    for (const timeframe of ['5m', '4H', '1H']) {
      await pick(page, timeframe)
      await expect.poll(async () => { const v = await view(page); return v.last === v.newest }).toBe(true)
    }
    await goBack(page, 2)
    await page.waitForTimeout(400)
    // The day chart has the newest bar on screen; asking for the newest bar there lets go of the old moment.
    await pick(page, '1D')
    await page.getByTestId('pane-anchor').getByLabel('回到最新 K 線').click()
    await pick(page, '5m')
    await expect.poll(async () => { const v = await view(page); return v.last === v.newest }).toBe(true)
    // The replay carries on from there.
    const { newest } = await view(page)
    await page.getByTestId('replay-unit').selectOption('15m')
    await page.getByTestId('replay-step').click()
    await expect.poll(async () => { const v = await view(page); return v.last === v.newest && v.newest > newest }).toBe(true)
  })

  test('the replay goes on while the chart is kept in the past', async ({ page }) => {
    await openWorkspace(page)
    await goBack(page, 2)
    await page.waitForTimeout(400)
    await pick(page, '15m')
    const before = await view(page)
    await page.getByTestId('replay-unit').selectOption('15m')
    for (let i = 0; i < 3; i++) {
      const cursor = await page.getByTestId('replay-cursor').innerText()
      await page.getByTestId('replay-step').click()
      await expect(page.getByTestId('replay-cursor')).not.toHaveText(cursor)
    }
    const after = await view(page)
    expect([after.first, after.last]).toEqual([before.first, before.last])
  })
})
