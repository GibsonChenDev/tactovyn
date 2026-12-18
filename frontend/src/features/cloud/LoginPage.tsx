import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { APP_INFO_KEY } from '@/app/appInfo'
import { api, type AppInfo } from '@/shared/api/client'
import { Button } from '@/shared/ui/Button'
import { controlClass } from '@/shared/ui/controlClass'
import { Field } from '@/shared/ui/Field'
import { Logo } from '@/shared/ui/Logo'

/** Cloud report service: sign-in for invited accounts. There is no registration. */
export function LoginPage() {
  const client = useQueryClient()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const signIn = useMutation({
    mutationFn: () => api.signIn(username, password),
    onSuccess: (user) => {
      client.setQueryData<AppInfo>(APP_INFO_KEY, (info) => (info ? { ...info, user } : info))
    },
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (username.trim() && password && !signIn.isPending) signIn.mutate()
  }
  return (
    <main className="flex h-full items-center justify-center overflow-y-auto px-6 py-10">
      <div className="w-full max-w-[380px]">
        <div className="flex justify-center">
          <Logo />
        </div>
        <form onSubmit={submit} className="mt-7 rounded-lg border border-border bg-surface p-6 shadow-pop" data-testid="login-form">
          <h1 className="text-[17px] font-semibold tracking-[-0.01em] text-text">登入報表後台</h1>
          <p className="mt-1 text-[13px] text-muted">檢視從桌面版上傳的回測與交易報表。</p>
          <div className="mt-5 flex flex-col gap-4">
            <Field label="帳號">
              {(control) => (
                <input
                  {...control}
                  autoFocus
                  autoComplete="username"
                  autoCapitalize="none"
                  spellCheck={false}
                  maxLength={80}
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  className={controlClass}
                  data-testid="login-username"
                />
              )}
            </Field>
            <Field label="密碼">
              {(control) => (
                <input
                  {...control}
                  type="password"
                  autoComplete="current-password"
                  maxLength={200}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className={controlClass}
                  data-testid="login-password"
                />
              )}
            </Field>
          </div>
          {signIn.isError ? (
            <p role="alert" className="mt-4 rounded-md border border-loss/40 bg-loss/10 px-3 py-2 text-xs text-loss" data-testid="login-error">
              {signIn.error.message}
            </p>
          ) : null}
          <Button type="submit" variant="primary" className="mt-5 w-full" disabled={!username.trim() || !password || signIn.isPending} data-testid="login-submit">
            {signIn.isPending ? '登入中…' : '登入'}
          </Button>
        </form>
        <p className="mt-4 text-center text-xs leading-relaxed text-faint">帳號由管理者建立，不開放註冊。忘記密碼請聯絡管理者重設。</p>
      </div>
    </main>
  )
}
