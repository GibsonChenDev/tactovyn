import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { BacktestsPage } from '@/features/sessions/BacktestsPage'
import { SettingsPage } from '@/features/settings/SettingsPage'
import { StrategyPage } from '@/features/strategy/StrategyPage'
import { WorkspacePage } from '@/features/workspace/WorkspacePage'
import { TooltipProvider } from '@/shared/ui/Tooltip'
import { AppShell } from './AppShell'

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false, staleTime: 60_000 } },
})

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <TooltipProvider delayDuration={350}>
        <BrowserRouter>
          <Routes>
            <Route element={<AppShell />}>
              <Route index element={<BacktestsPage />} />
              <Route path="strategy" element={<StrategyPage />} />
              <Route path="settings" element={<SettingsPage />} />
            </Route>
            <Route path="sessions/:sessionId" element={<WorkspacePage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </BrowserRouter>
      </TooltipProvider>
    </QueryClientProvider>
  )
}
