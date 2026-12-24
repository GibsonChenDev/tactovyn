import { expect, type Locator, type Page } from '@playwright/test'

export const SHOTS = '../docs/screenshots/m1'
export const EURUSD_DATASET = 'synthetic-eurusd-20250301-20250331-v1'
export const XAUUSD_DATASET = 'synthetic-xauusd-20250301-20250331-v1'

export interface CreatedSession {
  id: string
  name: string
  cursor_utc_ms: number
}

/** Create a session through the API, for tests that are not about the creation form. */
export async function createSession(page: Page, overrides: Record<string, unknown> = {}): Promise<CreatedSession> {
  const response = await page.request.post('/api/v1/sessions', {
    data: {
      command_id: crypto.randomUUID(),
      request: {
        mode: 'MANUAL',
        symbol: 'EURUSD',
        dataset_id: EURUSD_DATASET,
        start_date: '2025-03-19',
        end_date: '2025-03-31',
        strategy_id: 'mtf_structure_choch',
        strategy_version: '0.1.0',
        ...overrides,
      },
    },
  })
  expect(response.status()).toBe(201)
  return (await response.json()) as CreatedSession
}

export async function chartsReady(page: Page) {
  await expect(page.getByTestId('chart-anchor')).toHaveAttribute('data-status', 'ready')
  await expect(page.getByTestId('chart-confirm')).toHaveAttribute('data-status', 'ready')
}

export async function openWorkspace(page: Page, overrides: Record<string, unknown> = {}): Promise<CreatedSession> {
  const session = await createSession(page, overrides)
  await page.goto(`/sessions/${session.id}`)
  await chartsReady(page)
  return session
}

/**
 * Arms a drawing tool from the rail. Tools that share a rail button are picked from its list
 * unless that button already shows them.
 */
export async function pickTool(page: Page, id: string) {
  const shown = page.getByTestId(`tool-${id}`)
  if (await shown.isVisible()) {
    await shown.click()
  } else {
    for (const more of await page.locator('[data-testid^="tool-more-"]').all()) {
      await more.click()
      const item = page.getByTestId(`tool-pick-${id}`)
      if (await item.isVisible()) {
        await item.click()
        break
      }
      await page.keyboard.press('Escape')
    }
  }
  await expect(page.getByTestId(`tool-${id}`)).toHaveAttribute('aria-pressed', 'true')
}

/** Click at a fractional position inside a chart. */
export async function clickAt(page: Page, chart: Locator, fx: number, fy: number) {
  const box = (await chart.boundingBox())!
  const x = box.x + box.width * fx
  const y = box.y + box.height * fy
  await page.mouse.move(x, y, { steps: 4 })
  await page.mouse.click(x, y)
}

export async function expectNoPageOverflow(page: Page) {
  const overflow = await page.evaluate(() => ({
    x: document.documentElement.scrollWidth > window.innerWidth,
    y: document.documentElement.scrollHeight > window.innerHeight,
  }))
  expect(overflow).toEqual({ x: false, y: false })
}

/** What a chart may draw of the strategy: overlay id to the time it starts and ends at, UTC ms. */
export type Marks = Record<string, [number, number]>

/**
 * The chart draws every mark that touches the bars on screen, and none that is not in `marks`.
 * Marks that are off screen may or may not be drawn.
 */
export async function expectStructure(page: Page, chartId: 'anchor' | 'confirm', marks: Marks) {
  const differences = () =>
    page.evaluate(
      ([id, expected]) => {
        interface C {
          getOverlays: (f: { groupId: string }) => { id: string }[]
          getVisibleRange: () => { from: number; to: number }
          getDataList: () => { timestamp: number }[]
        }
        const chart = (window as unknown as { __tactovynCharts: Map<string, C> }).__tactovynCharts.get(id as string)!
        const bars = chart.getDataList()
        const { from, to } = chart.getVisibleRange()
        const [first, last] = [bars[Math.max(0, from)]?.timestamp ?? 0, bars[Math.min(to, bars.length) - 1]?.timestamp ?? 0]
        const drawn = new Set(chart.getOverlays({ groupId: 'structure' }).map((overlay) => overlay.id))
        const onScreen = Object.entries(expected as Marks).filter(([, [start, end]]) => end >= first && start <= last)
        return {
          missing: onScreen.filter(([mark]) => !drawn.has(mark)).map(([mark]) => mark),
          unknown: [...drawn].filter((mark) => !(mark in (expected as Marks))),
        }
      },
      [chartId, marks] as const,
    )
  await expect.poll(differences).toEqual({ missing: [], unknown: [] })
}

export const VIEWPORTS = [
  [1440, 900],
  [1280, 720],
  [1024, 768],
] as const

/** Every data request of a page, but not those made before it starts: which product it is, and the preferences. */
export const PAGE_DATA = (url: URL) =>
  url.pathname.startsWith('/api/v1/') && !['/api/v1/app', '/api/v1/preferences'].includes(url.pathname)
