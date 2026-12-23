import { expect, type Page } from '@playwright/test'
import { clickAt, openWorkspace, pickTool, SHOTS } from './helpers'
import { test } from './test'

const rail = (page: Page) => page.getByRole('navigation', { name: '繪圖工具' })
const saved = (page: Page) => expect(page.getByTestId('drawing-save')).toHaveAttribute('data-state', 'saved')

interface StoredDrawing {
  id: string
  overlay: string
  points: { timestamp: number; value: number }[]
  style?: { color?: string; width?: number; dash?: string; fontSize?: number }
  text?: string
  locked?: boolean
}

/** The drawings as the backend stored them, once the workspace says they are saved. */
async function stored(page: Page, sessionId: string): Promise<StoredDrawing[]> {
  await saved(page)
  const response = await page.request.get(`/api/v1/sessions/${sessionId}/drawings`)
  return ((await response.json()) as { drawings: StoredDrawing[] }).drawings
}

async function drag(page: Page, from: { x: number; y: number }, to: { x: number; y: number }) {
  await page.mouse.move(from.x, from.y, { steps: 3 })
  await page.mouse.down()
  await page.mouse.move(to.x, to.y, { steps: 8 })
  await page.mouse.up()
}

test.describe('drawing tools added after TradingView comparison', () => {
  test.use({ viewport: { width: 1440, height: 900 } })

  test('long and short positions: one click places entry, stop and a 2R target; handles keep their shape', async ({ page }) => {
    const session = await openWorkspace(page)
    const anchor = page.getByTestId('chart-anchor')
    const box = (await anchor.boundingBox())!

    await pickTool(page, 'longPosition')
    await clickAt(page, anchor, 0.45, 0.5)
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '1')
    await expect(page.getByTestId('tool-cursor')).toHaveAttribute('aria-pressed', 'true')
    let [long] = await stored(page, session.id)
    expect(long?.overlay).toBe('tvLongPosition')
    const [entry, stop, target, end] = long!.points
    expect(stop!.value).toBeLessThan(entry!.value)
    expect(target!.value - entry!.value).toBeCloseTo(2 * (entry!.value - stop!.value), 8)
    expect(stop!.timestamp).toBe(entry!.timestamp)
    expect(end!.timestamp).toBeGreaterThan(entry!.timestamp)
    expect(end!.value).toBe(entry!.value)

    // Drag the stop handle down and sideways: only its price moves, the reward-to-risk drops.
    // The handle sits on the bar's centre, a few px from where the click was; find it.
    const stopY = box.y + box.height * 0.5 + 40
    for (const dx of [0, -3, 3, -6, 6]) {
      await clickAt(page, anchor, 0.47, 0.5)
      const x = box.x + box.width * 0.45 + dx
      await drag(page, { x, y: stopY }, { x: x + 60, y: stopY + 40 })
      ;[long] = await stored(page, session.id)
      if (long!.points[1]!.value < stop!.value && long!.points[0]!.value === entry!.value) break
      if (JSON.stringify(long!.points) !== JSON.stringify([entry, stop, target, end])) await page.keyboard.press('Control+z')
    }
    expect(long!.points[1]!.value).toBeLessThan(stop!.value)
    expect(long!.points[1]!.timestamp).toBe(entry!.timestamp)
    expect(long!.points[0]).toEqual(entry)

    await pickTool(page, 'shortPosition')
    await clickAt(page, anchor, 0.7, 0.3)
    const short = (await stored(page, session.id)).find((d) => d.overlay === 'tvShortPosition')!
    expect(short.points[1]!.value).toBeGreaterThan(short.points[0]!.value)
    expect(short.points[2]!.value).toBeLessThan(short.points[0]!.value)
    await clickAt(page, anchor, 0.95, 0.95)
    await page.screenshot({ path: `${SHOTS}/positions-1440x900-dark.png` })

    // Positions keep their profit/loss colours: their toolbar has no colour or line choices.
    await clickAt(page, anchor, 0.47, 0.5)
    await expect(page.getByTestId('drawing-toolbar')).toHaveAttribute('data-overlay', 'tvLongPosition')
    await expect(page.getByTestId('drawing-color')).toHaveCount(0)
    await expect(page.getByTestId('drawing-lock')).toBeVisible()
  })

  test('text: placed with one click, typed in a dialog, edited by double-click, styled; empty text is removed', async ({ page }) => {
    const session = await openWorkspace(page)
    const anchor = page.getByTestId('chart-anchor')
    const box = (await anchor.boundingBox())!

    await pickTool(page, 'text')
    await clickAt(page, anchor, 0.3, 0.3)
    const editor = page.getByTestId('text-editor')
    await expect(editor).toBeVisible()
    await page.getByTestId('text-editor-input').fill('BOS\n流動性')
    await page.getByTestId('text-editor-save').click()
    await expect(editor).toBeHidden()
    let [text] = await stored(page, session.id)
    expect(text).toMatchObject({ overlay: 'tvText', text: 'BOS\n流動性' })

    // Double-click edits it; Ctrl+Enter saves.
    const at = { x: box.x + box.width * 0.3 + 12, y: box.y + box.height * 0.3 + 8 }
    await page.mouse.dblclick(at.x, at.y)
    await expect(editor).toBeVisible()
    await expect(page.getByTestId('text-editor-input')).toHaveValue('BOS\n流動性')
    await page.getByTestId('text-editor-input').fill('CHoCH')
    await page.keyboard.press('Control+Enter')
    await expect(editor).toBeHidden()

    // Colour and size from its toolbar.
    await page.mouse.click(at.x, at.y)
    await expect(page.getByTestId('drawing-toolbar')).toHaveAttribute('data-overlay', 'tvText')
    await page.getByTestId('drawing-color').click()
    await page.getByTestId('drawing-color-2962FF').click()
    await page.getByTestId('drawing-font-size').click()
    await page.getByTestId('drawing-font-size-20').click()
    ;[text] = await stored(page, session.id)
    expect(text).toMatchObject({ text: 'CHoCH', style: { color: '#2962FF', fontSize: 20 } })
    await page.screenshot({ path: `${SHOTS}/text-toolbar-1440x900-dark.png` })

    // A new text left empty disappears.
    await clickAt(page, anchor, 0.95, 0.95)
    await pickTool(page, 'text')
    await clickAt(page, anchor, 0.6, 0.6)
    await expect(editor).toBeVisible()
    await page.getByRole('button', { name: '取消' }).click()
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '1')
  })

  test('arrow and line style: colour, width and dash are saved, undoable and given to the next drawing', async ({ page }) => {
    const session = await openWorkspace(page)
    const anchor = page.getByTestId('chart-anchor')

    // Level arrows and lines, so the points snapping to bars sideways cannot move them off the click.
    await pickTool(page, 'arrow')
    await clickAt(page, anchor, 0.2, 0.5)
    await clickAt(page, anchor, 0.4, 0.5)
    await clickAt(page, anchor, 0.95, 0.95)
    await clickAt(page, anchor, 0.3, 0.5) // the arrow's middle
    await expect(page.getByTestId('drawing-toolbar')).toHaveAttribute('data-overlay', 'tvArrow')
    await page.getByTestId('drawing-color').click()
    await page.getByTestId('drawing-color-F23645').click()
    await page.getByTestId('drawing-width').click()
    await page.getByTestId('drawing-width-3').click()
    await page.getByTestId('drawing-dash').click()
    await page.getByTestId('drawing-dash-dashed').click()
    let [arrow] = await stored(page, session.id)
    expect(arrow?.style).toEqual({ color: '#F23645', width: 3, dash: 'dashed' })
    await page.screenshot({ path: `${SHOTS}/style-toolbar-1440x900-dark.png` })

    await page.keyboard.press('Control+z')
    ;[arrow] = await stored(page, session.id)
    expect(arrow?.style).toEqual({ color: '#F23645', width: 3 })

    // The next arrow starts with the style chosen last.
    await pickTool(page, 'arrow')
    await clickAt(page, anchor, 0.55, 0.7)
    await clickAt(page, anchor, 0.7, 0.7)
    const second = (await stored(page, session.id)).find((d) => d.id !== arrow!.id)
    expect(second?.style).toEqual({ color: '#F23645', width: 3, dash: 'dashed' })

    // Trend lines and boxes take styles too; Fibonacci keeps its fixed colours.
    await page.keyboard.press('t')
    await clickAt(page, anchor, 0.1, 0.15)
    await clickAt(page, anchor, 0.3, 0.15)
    await clickAt(page, anchor, 0.95, 0.95)
    await clickAt(page, anchor, 0.2, 0.15)
    await expect(page.getByTestId('drawing-toolbar')).toHaveAttribute('data-overlay', 'segment')
    await expect(page.getByTestId('drawing-width')).toBeVisible()
  })

  test('connected line: one segment per click, points taken back, ended four ways, ready for the next', async ({ page }) => {
    const session = await openWorkspace(page)
    const anchor = page.getByTestId('chart-anchor')
    const armed = (tool: string) => expect(page.getByTestId(`tool-${tool}`)).toHaveAttribute('aria-pressed', 'true')
    const box = (await anchor.boundingBox())!
    const paths = async () => (await stored(page, session.id)).map((d) => [d.overlay, d.points.length])

    await page.keyboard.press('p')
    await armed('path')
    for (const [x, y] of [[0.1, 0.8], [0.2, 0.3], [0.3, 0.7], [0.4, 0.2]] as const) await clickAt(page, anchor, x, y)
    await page.mouse.move(box.x + box.width * 0.5, box.y + box.height * 0.6, { steps: 4 })
    await page.screenshot({ path: `${SHOTS}/path-drawing-1440x900-dark.png` })
    await page.keyboard.press('Control+z')
    await page.keyboard.press('Backspace')
    await clickAt(page, anchor, 0.35, 0.5)
    // A double-click ends it on the point of its first click.
    await page.mouse.move(box.x + box.width * 0.5, box.y + box.height * 0.3, { steps: 4 })
    await page.mouse.dblclick(box.x + box.width * 0.5, box.y + box.height * 0.3)
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '1')
    await armed('path')
    expect(await paths()).toEqual([['tvPath', 4]])
    const [first] = await stored(page, session.id)
    expect(first!.points.map((p) => p.timestamp)).toEqual([...first!.points.map((p) => p.timestamp)].sort((a, b) => a - b))

    // Right-click and Enter end a line too, without a point where the mouse happens to be.
    await clickAt(page, anchor, 0.1, 0.9)
    await clickAt(page, anchor, 0.3, 0.85)
    await page.mouse.move(box.x + box.width * 0.6, box.y + box.height * 0.8, { steps: 4 })
    await page.mouse.click(box.x + box.width * 0.6, box.y + box.height * 0.8, { button: 'right' })
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '2')
    await armed('path')
    for (const x of [0.4, 0.5, 0.6]) await clickAt(page, anchor, x, 0.9)
    await page.keyboard.press('Enter')
    await armed('path')
    // One point is not a line.
    await clickAt(page, anchor, 0.7, 0.9)
    await page.keyboard.press('Enter')
    expect(await paths()).toEqual([['tvPath', 4], ['tvPath', 2], ['tvPath', 3]])

    // Esc keeps what was clicked and leaves the tool. So does right-clicking with nothing begun.
    await clickAt(page, anchor, 0.6, 0.1)
    await clickAt(page, anchor, 0.7, 0.15)
    await page.keyboard.press('Escape')
    await armed('cursor')
    expect(await paths()).toHaveLength(4)
    await page.keyboard.press('p')
    await page.mouse.click(box.x + box.width * 0.5, box.y + box.height * 0.5, { button: 'right' })
    await armed('cursor')

    // Undo now takes back a whole line. A line is selected on any segment and takes styles.
    await page.keyboard.press('Control+z')
    expect(await paths()).toHaveLength(3)
    await clickAt(page, anchor, 0.5, 0.9)
    await expect(page.getByTestId('drawing-toolbar')).toHaveAttribute('data-overlay', 'tvPath')
    await page.getByTestId('drawing-width').click()
    await page.getByTestId('drawing-width-3').click()
    expect((await stored(page, session.id))[2]!.style).toEqual({ width: 3 })
    await page.keyboard.press('Delete')
    expect(await paths()).toEqual([['tvPath', 4], ['tvPath', 2]])
  })

  test('a connected line runs on one chart, and picking a price or another tool ends it', async ({ page }) => {
    const session = await openWorkspace(page)
    const anchor = page.getByTestId('chart-anchor')
    const confirm = page.getByTestId('chart-confirm')
    await page.keyboard.press('p')
    await clickAt(page, anchor, 0.1, 0.2)
    await clickAt(page, anchor, 0.3, 0.3)
    await clickAt(page, confirm, 0.2, 0.2) // ends the line on the other chart and starts one here
    await clickAt(page, confirm, 0.4, 0.3)
    await clickAt(page, confirm, 0.6, 0.2)
    await page.getByTestId('sl-price-pick').click()
    await expect(page.getByTestId('tool-cursor')).toHaveAttribute('aria-pressed', 'true')
    const drawn = (await stored(page, session.id)) as (StoredDrawing & { chartId: string })[]
    expect(drawn.map((d) => [d.chartId, d.points.length])).toEqual([['anchor', 2], ['confirm', 3]])

    // Leaving the page halfway keeps the part already clicked.
    await page.keyboard.press('p')
    for (const x of [0.1, 0.3, 0.5]) await clickAt(page, anchor, x, 0.8)
    await page.getByTestId('back-to-list').click()
    await expect
      .poll(async () => {
        const response = await page.request.get(`/api/v1/sessions/${session.id}/drawings`)
        return ((await response.json()) as { drawings: StoredDrawing[] }).drawings.map((d) => d.points.length)
      })
      .toEqual([2, 3, 3])
  })

  test('brush: drawn while pressed, follows the mouse, thinned out, kept after a reload, styled and moved', async ({ page }) => {
    const session = await openWorkspace(page)
    const anchor = page.getByTestId('chart-anchor')
    const box = (await anchor.boundingBox())!
    const centre = { x: box.x + box.width * 0.35, y: box.y + box.height * 0.5 }
    const circle = Array.from({ length: 121 }, (_, i) => ({
      x: centre.x + 60 * Math.cos((i / 60) * Math.PI),
      y: centre.y + 45 * Math.sin((i / 60) * Math.PI),
    }))
    const stroke = async (points: { x: number; y: number }[]) => {
      await page.mouse.move(points[0]!.x, points[0]!.y)
      await page.mouse.down()
      for (const p of points.slice(1)) await page.mouse.move(p.x, p.y)
      await page.mouse.up()
    }

    // The magnet is for bar prices; it must not bend a stroke.
    await page.getByTestId('magnet').click()
    await page.getByTestId('magnet-strong').click()
    await page.keyboard.press('b')
    await stroke(circle)
    await stroke([0, 1, 2, 3, 4, 5].map((i) => ({ x: box.x + box.width * 0.6 + i * 18, y: box.y + box.height * 0.8 + (i % 2) * 30 })))
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '2')
    await expect(page.getByTestId('tool-brush')).toHaveAttribute('aria-pressed', 'true')
    // A click or a double-click draws nothing.
    await page.mouse.click(centre.x, centre.y)
    await page.mouse.dblclick(centre.x + 30, centre.y)
    await page.keyboard.press('Escape')
    const [round, zigzag] = await stored(page, session.id)
    expect(await stored(page, session.id)).toHaveLength(2)
    expect(round!.overlay).toBe('tvBrush')
    expect(round!.points.length).toBeGreaterThan(20)
    expect(round!.points.length).toBeLessThan(80) // of 121
    expect(zigzag!.points).toHaveLength(6) // every corner of a fast stroke is kept

    // Its highest and lowest prices are the ones under the top and bottom of the circle.
    const prices = await page.evaluate((ys) => {
      const charts = (window as unknown as { __tactovynCharts: Map<string, { convertFromPixel: (p: unknown[], o: unknown) => { value: number }[] }> }).__tactovynCharts
      return charts.get('anchor')!.convertFromPixel(ys.map((y) => ({ x: 0, y })), { paneId: 'candle_pane' }).map((p) => p.value)
    }, [centre.y - 45 - box.y, centre.y + 45 - box.y, 0, 1])
    const pixel = Math.abs(prices[2]! - prices[3]!)
    const values = round!.points.map((p) => p.value)
    expect(Math.abs(Math.max(...values) - prices[0]!)).toBeLessThan(1.5 * pixel)
    expect(Math.abs(Math.min(...values) - prices[1]!)).toBeLessThan(1.5 * pixel)

    // Clicking where the mouse drew selects it: the stroke lies under the mouse's own path.
    await page.reload()
    await expect(anchor).toHaveAttribute('data-status', 'ready')
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '2')
    await page.mouse.move(centre.x - 60, centre.y, { steps: 3 })
    await page.mouse.click(centre.x - 60, centre.y)
    await expect(page.getByTestId('drawing-toolbar')).toHaveAttribute('data-overlay', 'tvBrush')
    await page.getByTestId('drawing-color').click()
    await page.getByTestId('drawing-color-2962FF').click()
    await page.getByTestId('drawing-width').click()
    await page.getByTestId('drawing-width-3').click()
    await page.screenshot({ path: `${SHOTS}/brush-1440x900-dark.png` })
    await drag(page, { x: centre.x - 60, y: centre.y }, { x: centre.x - 20, y: centre.y + 40 })
    const moved = (await stored(page, session.id))[0]!
    expect(moved.style).toEqual({ color: '#2962FF', width: 3 })
    expect(moved.points).toHaveLength(round!.points.length)
    expect(moved.points[0]!.timestamp).toBeGreaterThan(round!.points[0]!.timestamp)
    expect(moved.points[0]!.value).toBeLessThan(round!.points[0]!.value)

    // The next stroke starts with that style.
    await page.keyboard.press('b')
    await stroke([0, 1, 2, 3].map((i) => ({ x: box.x + 60 + i * 20, y: box.y + box.height * 0.85 + i * 5 })))
    await page.keyboard.press('Escape')
    expect((await stored(page, session.id))[2]!.style).toEqual({ color: '#2962FF', width: 3 })
  })

  test('magnet snaps to a bar price; locks stop dragging', async ({ page }) => {
    const session = await openWorkspace(page)
    const anchor = page.getByTestId('chart-anchor')
    const box = (await anchor.boundingBox())!

    await page.getByTestId('magnet').click()
    await page.getByTestId('magnet-strong').click()
    await expect(page.getByTestId('magnet')).toHaveAttribute('data-mode', 'strong')
    await page.keyboard.press('h')
    await clickAt(page, anchor, 0.5, 0.37) // inside the bars: the right of the chart is past the replay position
    const [line] = await stored(page, session.id)
    const bars = (await (
      await page.request.get(`/api/v1/sessions/${session.id}/bars?timeframe=1H&limit=800`)
    ).json()) as { bars: { open: string; high: string; low: string; close: string }[] }
    const prices = new Set(bars.bars.flatMap((b) => [b.open, b.high, b.low, b.close].map(Number)))
    expect(prices.has(line!.points[0]!.value)).toBe(true)
    await page.getByTestId('magnet').click()
    await page.getByTestId('magnet-off').click()

    for (const y of [0.2, 0.3, 0.6]) {
      await page.keyboard.press('h')
      await clickAt(page, anchor, 0.5, y)
    }
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '4')

    // A locked line can be selected but not dragged.
    const drawn = await stored(page, session.id)
    const target = drawn.find((d) => Math.abs(d.points[0]!.value - drawn[2]!.points[0]!.value) < 1e-12)!
    const y = box.y + box.height * 0.3
    await page.mouse.click(box.x + box.width * 0.3, y)
    await expect(page.getByTestId('drawing-toolbar')).toBeVisible()
    await page.getByTestId('drawing-lock').click()
    await expect(page.getByTestId('drawing-lock')).toHaveAttribute('aria-pressed', 'true')
    await drag(page, { x: box.x + box.width * 0.3, y }, { x: box.x + box.width * 0.3, y: y + 80 })
    let after = (await stored(page, session.id)).find((d) => d.id === target.id)!
    expect(after.locked).toBe(true)
    expect(after.points).toEqual(target.points)

    // Unlocked, it moves; with "lock all" on, nothing does.
    await page.mouse.click(box.x + box.width * 0.3, y)
    await page.getByTestId('drawing-lock').click()
    await drag(page, { x: box.x + box.width * 0.3, y }, { x: box.x + box.width * 0.3, y: y + 80 })
    after = (await stored(page, session.id)).find((d) => d.id === target.id)!
    expect(after.points[0]!.value).toBeLessThan(target.points[0]!.value)
    await page.getByTestId('lock-all-drawings').click()
    await expect(page.getByTestId('lock-all-drawings')).toHaveAttribute('aria-pressed', 'true')
    const moved = after.points
    await drag(page, { x: box.x + box.width * 0.3, y: y + 80 }, { x: box.x + box.width * 0.3, y: y + 160 })
    after = (await stored(page, session.id)).find((d) => d.id === target.id)!
    expect(after.points).toEqual(moved)
    await page.screenshot({ path: `${SHOTS}/lock-all-1440x900-dark.png` })
    await page.getByTestId('lock-all-drawings').click()
  })

  test('the tool rail fits a 1024x768 window without scrolling', async ({ page }) => {
    await page.setViewportSize({ width: 1024, height: 768 })
    await openWorkspace(page)
    const overflow = await rail(page).evaluate((el) => el.scrollHeight > el.clientHeight)
    expect(overflow).toBe(false)
    await page.getByTestId('tool-more-lines').click()
    await expect(page.getByTestId('tool-menu-lines')).toBeVisible()
    await page.screenshot({ path: `${SHOTS}/tool-menu-1024x768-dark.png` })
  })
})
