import { BookOpen, ChartNoAxesCombined, LineChart, LogOut, Moon, Settings, Sun, UserRound, type LucideIcon } from 'lucide-react'
import { NavLink, Outlet } from 'react-router-dom'
import { UpdateNotice } from '@/features/update/UpdateNotice'
import { cn } from '@/shared/lib/cn'
import { useTheme } from '@/shared/theme/theme'
import { IconButton } from '@/shared/ui/IconButton'
import { Logo, LogoMark } from '@/shared/ui/Logo'
import { ROLE_LABEL, useAppInfo, useSignOut } from './appInfo'

interface NavItem {
  to: string
  label: string
  icon: LucideIcon
  end: boolean
}

const DESKTOP_NAV: NavItem[] = [
  { to: '/', label: '回測', icon: LineChart, end: true },
  { to: '/strategy', label: '策略', icon: BookOpen, end: false },
  { to: '/settings', label: '設定', icon: Settings, end: false },
]

const CLOUD_NAV: NavItem[] = [
  { to: '/', label: '報表', icon: ChartNoAxesCombined, end: true },
  { to: '/settings', label: '帳號', icon: UserRound, end: false },
]

/** Frame of the list pages. The workspace has its own top bar so charts get the full width. */
export function AppShell() {
  const theme = useTheme((s) => s.theme)
  const toggleTheme = useTheme((s) => s.toggle)
  const info = useAppInfo().data
  const cloud = info?.mode === 'cloud'
  return (
    <div className="flex h-full">
      <aside className="flex w-14 shrink-0 flex-col border-r border-border bg-surface xl:w-52">
        <div className="flex h-14 items-center justify-center px-4 xl:justify-start">
          <span className="hidden xl:block">
            <Logo />
          </span>
          <span className="xl:hidden">
            <LogoMark />
          </span>
        </div>
        <nav aria-label="主要導覽" className="flex flex-1 flex-col gap-0.5 px-2">
          {(cloud ? CLOUD_NAV : DESKTOP_NAV).map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              aria-label={label}
              className={({ isActive }) =>
                cn(
                  'flex h-9 items-center justify-center gap-2.5 rounded-md px-2.5 text-[13px] text-muted transition-colors duration-150 xl:justify-start',
                  'hover:bg-hover hover:text-text',
                  isActive && 'bg-elevated font-medium text-text',
                )
              }
            >
              <Icon size={17} />
              <span className="hidden xl:inline">{label}</span>
            </NavLink>
          ))}
        </nav>
        {info?.mode === 'desktop' ? <UpdateNotice /> : null}
        {cloud && info.user ? <SignedIn username={info.user.username} role={info.user.role} /> : null}
        <div className="flex items-center justify-center border-t border-border p-2 xl:justify-end">
          <IconButton
            label={theme === 'dark' ? '切換為淺色主題' : '切換為深色主題'}
            onClick={toggleTheme}
            tooltipSide="right"
            data-testid="theme-toggle"
          >
            {theme === 'dark' ? <Sun size={17} /> : <Moon size={17} />}
          </IconButton>
        </div>
      </aside>
      <main className="flex min-w-0 flex-1 flex-col overflow-y-auto">
        <Outlet />
      </main>
    </div>
  )
}

function SignedIn({ username, role }: { username: string; role: string }) {
  const signOut = useSignOut()
  return (
    <div className="flex items-center justify-center gap-2 border-t border-border px-2 py-2 xl:justify-between xl:pl-4">
      <div className="hidden min-w-0 xl:block">
        <p className="truncate text-[13px] font-medium text-text" data-testid="signed-in-user">
          {username}
        </p>
        <p className="text-[11px] text-faint">{ROLE_LABEL[role] ?? role}</p>
      </div>
      <IconButton label="登出" onClick={() => signOut.mutate()} disabled={signOut.isPending} tooltipSide="right" data-testid="sign-out">
        <LogOut size={16} />
      </IconButton>
    </div>
  )
}
