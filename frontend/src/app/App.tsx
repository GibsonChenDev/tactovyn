import { QueryClient, QueryClientProvider, useQueryClient } from '@tanstack/react-query'
import { lazy, Suspense, useEffect } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { CloudAccountPage } from '@/features/cloud/CloudAccountPage'
import { CloudReportsPage } from '@/features/cloud/CloudReportsPage'
import { LoginPage } from '@/features/cloud/LoginPage'
import { BacktestsPage } from '@/features/sessions/BacktestsPage'
import { SettingsPage } from '@/features/settings/SettingsPage'
import { StrategyPage } from '@/features/strategy/StrategyPage'
import { WorkspacePage } from '@/features/workspace/WorkspacePage'
import { setSignedOutHandler } from '@/shared/api/client'
import { Button } from '@/shared/ui/Button'
import { PageState } from '@/shared/ui/PageState'
import { TooltipProvider } from '@/shared/ui/Tooltip'
import { forgetAccount, useAppInfo } from './appInfo'
import { AppShell } from './AppShell'

// The report brings its own chart library; it is loaded when a report is first opened.
const ReportPage = lazy(() => import('@/features/reports/ReportPage').then((m) => ({ default: m.ReportPage })))

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false, staleTime: 60_000 } },
})

const report = (
  <Route
    path="sessions/:sessionId/report"
    element={
      <Suspense fallback={<PageState title="載入報表中…" className="h-full" />}>
        <ReportPage />
      </Suspense>
    }
  />
)

/** Desktop program: backtests on this computer. */
function DesktopRoutes() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<BacktestsPage />} />
        <Route path="strategy" element={<StrategyPage />} />
        <Route path="settings" element={<SettingsPage />} />
        {report}
      </Route>
      <Route path="sessions/:sessionId" element={<WorkspacePage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

/** Cloud report service: uploaded reports, read only. */
function CloudRoutes() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<CloudReportsPage />} />
        <Route path="settings" element={<CloudAccountPage />} />
        {report}
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

function Product() {
  const client = useQueryClient()
  const info = useAppInfo()
  useEffect(() => {
    // A sign-in that ended (expired, password changed elsewhere) returns to the sign-in
    // page, and nothing the previous visitor loaded stays in memory.
    setSignedOutHandler(() => forgetAccount(client))
  }, [client])

  if (info.isPending) return <PageState title="載入中…" className="h-full" />
  if (info.isError) {
    return (
      <PageState
        title="無法連線到 Tactovyn"
        body={info.error.message}
        action={<Button onClick={() => void info.refetch()}>重試</Button>}
        className="h-full"
      />
    )
  }
  if (info.data.mode !== 'cloud') return <DesktopRoutes />
  return info.data.user ? <CloudRoutes /> : <LoginPage />
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <TooltipProvider delayDuration={350}>
        <BrowserRouter>
          <Product />
        </BrowserRouter>
      </TooltipProvider>
    </QueryClientProvider>
  )
}
