import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { api, type AppInfo } from '@/shared/api/client'

export const APP_INFO_KEY = ['app'] as const

/** Which product this is and who is signed in. Loaded once, before any page. */
export function useAppInfo() {
  return useQuery({ queryKey: APP_INFO_KEY, queryFn: api.appInfo, staleTime: Infinity, retry: 2 })
}

/** True on the cloud report service, where reports are uploaded copies and nothing is computed. */
export function useIsCloud(): boolean {
  return useAppInfo().data?.mode === 'cloud'
}

export const ROLE_LABEL: Record<string, string> = { ADMIN: '管理者', INVESTOR: '投資人', LOCAL: '單機' }

/** Back to the sign-in page, keeping nothing the account loaded in this browser. */
export function forgetAccount(client: QueryClient): void {
  const known = client.getQueryData<AppInfo>(APP_INFO_KEY)
  if (!known?.user) return
  // The app-info query itself must stay: the page that decides what to show watches it.
  client.removeQueries({ predicate: (query) => query.queryKey[0] !== APP_INFO_KEY[0] })
  client.setQueryData<AppInfo>(APP_INFO_KEY, { ...known, user: null })
}

export function useSignOut() {
  const client = useQueryClient()
  const navigate = useNavigate()
  return useMutation({
    mutationFn: api.signOut,
    onSettled: () => {
      forgetAccount(client)
      // Whoever signs in next starts at the list, not on the page that was left.
      void navigate('/', { replace: true })
    },
  })
}
