import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { lazy, Suspense } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { BacktestsPage } from '@/features/sessions/BacktestsPage'
import { SettingsPage } from '@/features/settings/SettingsPage'
import { StrategyPage } from '@/features/strategy/StrategyPage'
import { WorkspacePage } from '@/features/workspace/WorkspacePage'
import { PageState } from '@/shared/ui/PageState'
import { TooltipProvider } from '@/shared/ui/Tooltip'
import { AppShell } from './AppShell'

// The report brings its own chart library; it is loaded when a report is first opened.
const ReportPage = lazy(() => import('@/features/reports/ReportPage').then((m) => ({ default: m.ReportPage })))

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
              <Route
                path="sessions/:sessionId/report"
                element={
                  <Suspense fallback={<PageState title="載入報表中…" className="h-full" />}>
                    <ReportPage />
                  </Suspense>
                }
              />
            </Route>
            <Route path="sessions/:sessionId" element={<WorkspacePage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </BrowserRouter>
      </TooltipProvider>
    </QueryClientProvider>
  )
}
