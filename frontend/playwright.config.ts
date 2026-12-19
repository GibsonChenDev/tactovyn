import { defineConfig } from '@playwright/test'

/**
 * E2E runs against a real backend that serves only the labelled synthetic datasets, on its
 * own ports and data directory, so results do not depend on which market data is installed.
 */
const API_PORT = 8010
const WEB_PORT = 5183
const MARKET_DIR = '../data/e2e-market'
/** Fresh application database for every run, separate from the developer's own. */
const APP_DIR = '../data/e2e-app'
/**
 * A cloud report service next to the desktop one, with its own database, so uploads travel
 * between two real services. It serves the built web UI itself, as the deployed one does.
 */
const CLOUD_PORT = 8011
const CLOUD_DIR = '../data/e2e-cloud'
const CLOUD_ENV = {
  TACTOVYN_MODE: 'cloud',
  TACTOVYN_DATA_DIR: CLOUD_DIR,
  TACTOVYN_COOKIE_SECURE: 'false', // the test browser talks plain http
  TACTOVYN_ADMIN_USERNAME: 'e2e-admin',
  TACTOVYN_ADMIN_PASSWORD: 'e2e-admin-password',
}

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  reporter: [['list']],
  use: {
    baseURL: `http://127.0.0.1:${WEB_PORT}`,
    trace: 'off',
    locale: 'zh-TW',
    timezoneId: 'Asia/Taipei',
  },
  webServer: [
    {
      command: `rm -rf ${APP_DIR} && uv run tactovyn data seed-synthetic --out ${MARKET_DIR} && uv run uvicorn app.main:app --port ${API_PORT}`,
      cwd: '../backend',
      url: `http://127.0.0.1:${API_PORT}/healthz`,
      // Downloads off: no test may reach Exness, and forms then default to the seeded data.
      env: { TACTOVYN_MARKET_DATA_DIR: MARKET_DIR, TACTOVYN_DATA_DIR: APP_DIR, TACTOVYN_DATA_DOWNLOAD: 'false' },
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: `npx vite --port ${WEB_PORT} --strictPort --host 127.0.0.1`,
      url: `http://127.0.0.1:${WEB_PORT}`,
      env: { TACTOVYN_API_TARGET: `http://127.0.0.1:${API_PORT}` },
      reuseExistingServer: false,
    },
    {
      command:
        `rm -rf ${CLOUD_DIR} && (cd ../frontend && npm run build)` +
        ` && uv run tactovyn user add e2e-investor --password e2e-investor-password` +
        ` && uv run tactovyn user add e2e-other --password e2e-other-password` +
        ` && uv run uvicorn app.main:app --port ${CLOUD_PORT}`,
      cwd: '../backend',
      url: `http://127.0.0.1:${CLOUD_PORT}/healthz`,
      env: CLOUD_ENV,
      reuseExistingServer: false,
      timeout: 180_000,
    },
  ],
})
