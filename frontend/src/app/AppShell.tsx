import { BookOpen, LineChart, Moon, Settings, Sun } from 'lucide-react'
import { NavLink, Outlet } from 'react-router-dom'
import { cn } from '@/shared/lib/cn'
import { useTheme } from '@/shared/theme/theme'
import { IconButton } from '@/shared/ui/IconButton'
import { Logo, LogoMark } from '@/shared/ui/Logo'

const NAV = [
  { to: '/', label: '回測', icon: LineChart, end: true },
  { to: '/strategy', label: '策略', icon: BookOpen, end: false },
  { to: '/settings', label: '設定', icon: Settings, end: false },
] as const

/** Frame of the list pages. The workspace has its own top bar so charts get the full width. */
export function AppShell() {
  const theme = useTheme((s) => s.theme)
  const toggleTheme = useTheme((s) => s.toggle)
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
          {NAV.map(({ to, label, icon: Icon, end }) => (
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
