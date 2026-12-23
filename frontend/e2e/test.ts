import { test as base } from '@playwright/test'

/**
 * The desktop program keeps viewing preferences for its one user, so what one test switches
 * would still be switched in the next. Every test starts from the defaults.
 */
export const test = base.extend<{ defaultPreferences: void }>({
  defaultPreferences: [
    async ({ request }, use) => {
      const saved = (await (await request.get('/api/v1/preferences')).json()) as { values: Record<string, string> }
      const cleared = Object.fromEntries(Object.keys(saved.values).map((key) => [key, null]))
      await request.patch('/api/v1/preferences', { data: { values: cleared } })
      await use()
    },
    { auto: true },
  ],
})
