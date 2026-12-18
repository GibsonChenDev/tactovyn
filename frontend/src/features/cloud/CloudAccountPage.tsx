import { useMutation } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { ROLE_LABEL, useAppInfo, useSignOut } from '@/app/appInfo'
import { Group, Row } from '@/features/settings/SettingsPage'
import { api } from '@/shared/api/client'
import { DISPLAY_TIME_ZONE } from '@/shared/lib/time'
import { useTheme } from '@/shared/theme/theme'
import { Button } from '@/shared/ui/Button'
import { controlClass } from '@/shared/ui/controlClass'
import { Field } from '@/shared/ui/Field'
import { Segmented } from '@/shared/ui/Segmented'
import { newPasswordError } from './cloudView'

/** Cloud: the signed-in account and how the pages look. */
export function CloudAccountPage() {
  const theme = useTheme((s) => s.theme)
  const toggleTheme = useTheme((s) => s.toggle)
  const user = useAppInfo().data?.user
  const signOut = useSignOut()
  return (
    <div className="mx-auto flex w-full max-w-[960px] flex-1 flex-col px-6 py-6 lg:px-8">
      <header>
        <h1 className="text-[22px] font-semibold tracking-[-0.01em] text-text">帳號</h1>
      </header>

      <Group title="登入中的帳號">
        <Row label="帳號" hint={user?.role === 'ADMIN' ? '管理者可以檢視所有帳號上傳的報表。' : '只能檢視自己上傳的報表。'}>
          <span className="text-[13px] text-text" data-testid="account-username">
            {user?.username} · {ROLE_LABEL[user?.role ?? ''] ?? user?.role}
          </span>
        </Row>
        <Row label="登出" hint="登出後，這個瀏覽器需要重新輸入密碼。">
          <Button onClick={() => signOut.mutate()} disabled={signOut.isPending} data-testid="account-sign-out">
            登出
          </Button>
        </Row>
      </Group>

      <Group title="變更密碼" description="變更後，其他瀏覽器與已連結的桌面版都需要用新密碼重新登入或連結。">
        <PasswordForm />
      </Group>

      <Group title="顯示">
        <Row label="主題">
          <Segmented
            label="主題"
            size="md"
            value={theme}
            onChange={(next) => next !== theme && toggleTheme()}
            options={[
              { value: 'dark', label: '深色', testId: 'theme-dark' },
              { value: 'light', label: '淺色', testId: 'theme-light' },
            ]}
          />
        </Row>
        <Row label="時區" hint="報表上的時間都以這個時區顯示。">
          <span className="tabular text-[13px] text-text">{DISPLAY_TIME_ZONE}（UTC+8）</span>
        </Row>
      </Group>
    </div>
  )
}

function PasswordForm() {
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [again, setAgain] = useState('')
  const change = useMutation({
    mutationFn: () => api.changePassword(current, next),
    onSuccess: () => {
      setCurrent('')
      setNext('')
      setAgain('')
    },
  })
  const problem = next || again ? newPasswordError(next, again) : null
  const ready = Boolean(current) && Boolean(next) && !newPasswordError(next, again)
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (ready && !change.isPending) change.mutate()
  }
  const input = (value: string, onChange: (v: string) => void, autoComplete: string, testId: string) => (control: object) => (
    <input
      {...control}
      type="password"
      autoComplete={autoComplete}
      maxLength={200}
      value={value}
      onChange={(e) => {
        onChange(e.target.value)
        if (!change.isIdle) change.reset()
      }}
      className={controlClass}
      data-testid={testId}
    />
  )
  return (
    <form onSubmit={submit} className="flex flex-col gap-4 px-4 py-4" data-testid="password-form">
      <div className="grid gap-4 md:grid-cols-3">
        <Field label="目前的密碼">{input(current, setCurrent, 'current-password', 'password-current')}</Field>
        <Field label="新密碼" hint="至少 10 個字元">
          {input(next, setNext, 'new-password', 'password-new')}
        </Field>
        <Field label="再輸入一次新密碼" error={again && problem ? problem : undefined}>
          {input(again, setAgain, 'new-password', 'password-again')}
        </Field>
      </div>
      <div className="flex items-center gap-3">
        <Button type="submit" variant="primary" disabled={!ready || change.isPending} data-testid="password-submit">
          {change.isPending ? '變更中…' : '變更密碼'}
        </Button>
        {change.isError ? (
          <p role="alert" className="text-xs text-loss" data-testid="password-error">
            {change.error.message}
          </p>
        ) : null}
        {change.isSuccess ? (
          <p role="status" className="text-xs text-profit" data-testid="password-done">
            密碼已變更。
          </p>
        ) : null}
      </div>
    </form>
  )
}
