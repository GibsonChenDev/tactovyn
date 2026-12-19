import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { DEFAULT_CLOUD_URL, hostOf } from '@/features/cloud/cloudView'
import { api } from '@/shared/api/client'
import { formatDateTime } from '@/shared/lib/time'
import { Button } from '@/shared/ui/Button'
import { controlClass } from '@/shared/ui/controlClass'
import { Field } from '@/shared/ui/Field'

/** Desktop: link this program to a cloud report service, so reports can be uploaded to it. */
export function CloudLinkPanel() {
  const client = useQueryClient()
  const link = useQuery({ queryKey: ['cloud-link'], queryFn: api.cloudLink })
  const [url, setUrl] = useState(DEFAULT_CLOUD_URL)
  // The address is set for the user; typing another one is the exception.
  const [editingUrl, setEditingUrl] = useState(false)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const settle = () => {
    void client.invalidateQueries({ queryKey: ['cloud-link'] })
    void client.invalidateQueries({ queryKey: ['cloud-uploads'] })
  }
  const connect = useMutation({
    mutationFn: () => api.linkCloud(url, username, password),
    onSuccess: () => {
      setPassword('')
      settle()
    },
  })
  const disconnect = useMutation({ mutationFn: api.unlinkCloud, onSuccess: settle })

  if (link.isPending) return <p className="px-4 py-6 text-center text-[13px] text-muted">載入中…</p>
  if (link.isError) return <p className="px-4 py-6 text-center text-[13px] text-muted">無法載入：{link.error.message}</p>

  if (link.data.linked) {
    return (
      <div className="flex items-center justify-between gap-6 px-4 py-3" data-testid="cloud-linked">
        <div className="min-w-0">
          <p className="truncate text-[13px] text-text">
            已連結 <span className="font-medium">{hostOf(link.data.url ?? '')}</span> · 帳號 {link.data.username}
          </p>
          <p className="mt-0.5 text-xs text-faint">
            {link.data.linked_at_utc_ms ? `${formatDateTime(link.data.linked_at_utc_ms)} 連結 · ` : ''}
            到任一回測的報表頁按「上傳到後台」即可上傳。後台網址：{link.data.url}
          </p>
          {disconnect.isError ? (
            <p role="alert" className="mt-1 text-xs text-loss">
              {disconnect.error.message}
            </p>
          ) : null}
        </div>
        <Button onClick={() => disconnect.mutate()} disabled={disconnect.isPending} data-testid="cloud-unlink">
          解除連結
        </Button>
      </div>
    )
  }

  const ready = Boolean(url.trim() && username.trim() && password)
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (ready && !connect.isPending) connect.mutate()
  }
  return (
    <form onSubmit={submit} className="flex flex-col gap-4 px-4 py-4" data-testid="cloud-link-form">
      <div className="grid gap-4 md:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1fr)]">
        {editingUrl ? (
          <Field label="後台網址">
            {(control) => (
              <input
                {...control}
                inputMode="url"
                spellCheck={false}
                placeholder="https://"
                maxLength={300}
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                className={controlClass}
                data-testid="cloud-url"
              />
            )}
          </Field>
        ) : (
          <div className="flex min-w-0 flex-col gap-1.5">
            <span className="text-xs text-muted">後台網址</span>
            <div className="flex h-9 items-center gap-2">
              <span className="truncate text-[13px] text-text" data-testid="cloud-url-fixed">
                {hostOf(url)}
              </span>
              <button
                type="button"
                onClick={() => setEditingUrl(true)}
                className="shrink-0 text-xs text-muted underline-offset-2 hover:text-text hover:underline"
                data-testid="cloud-url-change"
              >
                變更
              </button>
            </div>
          </div>
        )}
        <Field label="帳號">
          {(control) => (
            <input {...control} autoCapitalize="none" spellCheck={false} maxLength={80} value={username} onChange={(e) => setUsername(e.target.value)} className={controlClass} data-testid="cloud-username" />
          )}
        </Field>
        <Field label="密碼">
          {(control) => (
            <input {...control} type="password" autoComplete="off" maxLength={200} value={password} onChange={(e) => setPassword(e.target.value)} className={controlClass} data-testid="cloud-password" />
          )}
        </Field>
      </div>
      <div className="flex items-center gap-3">
        <Button type="submit" variant="primary" disabled={!ready || connect.isPending} data-testid="cloud-link-submit">
          {connect.isPending ? '連結中…' : '連結'}
        </Button>
        {connect.isError ? (
          <p role="alert" className="text-xs text-loss" data-testid="cloud-link-error">
            {connect.error.message}
          </p>
        ) : (
          <p className="text-xs text-faint">密碼只用來向後台換取這台電腦專用的憑證，不會存在這台電腦。免費主機閒置後第一次連線約需一分鐘。</p>
        )}
      </div>
    </form>
  )
}
