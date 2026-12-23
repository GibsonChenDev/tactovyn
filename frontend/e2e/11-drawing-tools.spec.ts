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

  test('magnet snaps to a bar price; stay-in-drawing keeps the tool armed; locks stop dragging', async ({ page }) => {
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

    // Stay in drawing mode: three lines in a row, the tool still armed.
    await page.getByTestId('stay-in-draw-mode').click()
    await page.keyboard.press('h')
    for (const y of [0.2, 0.3, 0.6]) await clickAt(page, anchor, 0.5, y)
    await expect(rail(page)).toHaveAttribute('data-drawing-count', '4')
    await expect(page.getByTestId('tool-hline')).toHaveAttribute('aria-pressed', 'true')
    await page.keyboard.press('Escape')
    await page.getByTestId('stay-in-draw-mode').click()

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
