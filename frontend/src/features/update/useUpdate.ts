import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, type UpdateStatus } from '@/shared/api/client'
import { isSettling } from './updateView'

const UPDATE_KEY = ['update'] as const
const HOUR_MS = 60 * 60 * 1000

/** Desktop: the program's update status. Asked often only while it is changing. */
export function useUpdate(enabled = true) {
  return useQuery({
    queryKey: UPDATE_KEY,
    queryFn: api.update,
    enabled,
    refetchInterval: (query) => {
      const state = query.state.data?.state
      if (state === 'OFF') return false
      return state === undefined || isSettling(state) ? 2000 : HOUR_MS
    },
  })
}

export function useCheckUpdate() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: api.checkUpdate,
    onSuccess: (status) => client.setQueryData<UpdateStatus>(UPDATE_KEY, status),
  })
}

/** Closes the program; it installs the downloaded version and opens again. */
export function useRestartToUpdate() {
  return useMutation({ mutationFn: api.restartToUpdate })
}
