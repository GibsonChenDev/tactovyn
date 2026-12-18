import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { WorkspacePage } from '@/features/workspace/WorkspacePage'
import { TooltipProvider } from '@/shared/ui/Tooltip'

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false, staleTime: 60_000 } },
})

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <TooltipProvider delayDuration={350}>
        <WorkspacePage />
      </TooltipProvider>
    </QueryClientProvider>
  )
}
