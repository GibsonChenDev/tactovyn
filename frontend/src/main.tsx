import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import { loadPrefs, readPref } from '@/shared/lib/prefs'

async function start() {
  await loadPrefs()
  const theme = readPref('tactovyn.theme')
  if (theme === 'light' || theme === 'dark') document.documentElement.dataset.theme = theme
  // Loaded only now: the stores read the saved preferences when their modules are evaluated.
  const { default: App } = await import('./app/App')
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  )
}

void start()
