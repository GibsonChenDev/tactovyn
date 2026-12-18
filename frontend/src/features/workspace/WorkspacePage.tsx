import { useQuery } from '@tanstack/react-query'
import { Database, FlaskConical, Moon, Sun } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useDrawings, type ChartId } from '@/features/chart/drawings'
import { api, type Dataset } from '@/shared/api/client'
import { cn } from '@/shared/lib/cn'
import { useTheme } from '@/shared/theme/theme'
import { Button } from '@/shared/ui/Button'
import { IconButton } from '@/shared/ui/IconButton'
import { Logo } from '@/shared/ui/Logo'
import { ToggleChip } from '@/shared/ui/ToggleChip'
import { Tooltip } from '@/shared/ui/Tooltip'
import { ChartPane } from './ChartPane'
import { ToolRail } from './ToolRail'
import { TOOL_BY_SHORTCUT, TOOLS } from './tools'
import { useWorkspace } from './workspaceStore'

const SYMBOLS = ['EURUSD', 'XAUUSD'] as const
/** Below this width two professional charts do not fit; show one at a time (spec 05 §5). */
const DUAL_CHART_MIN_WIDTH = 1100

const dateFormat = new Intl.DateTimeFormat('zh-TW', {
  timeZone: 'Asia/Taipei',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
})

function useViewportWidth(): number {
  const [width, setWidth] = useState(() => window.innerWidth)
  useEffect(() => {
    const onResize = () => setWidth(window.innerWidth)
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [])
  return width
}

function useWorkspaceShortcuts() {
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null
      const typing = target?.closest('input, textarea, select, [contenteditable="true"]')
      const inDialog = document.querySelector('[role="dialog"]')
      if (typing || inDialog) return
      const store = useDrawings.getState()
      const mod = event.metaKey || event.ctrlKey
      const key = event.key.toLowerCase()
      if (mod && key === 'z') {
        event.preventDefault()
        if (event.shiftKey) store.redo()
        else store.undo()
      } else if (mod && key === 'y') {
        event.preventDefault()
        store.redo()
      } else if (event.key === 'Escape') {
        store.setTool('cursor')
      } else if ((event.key === 'Delete' || event.key === 'Backspace') && store.selectedId) {
        event.preventDefault()
        store.remove(store.selectedId)
      } else if (!mod && !event.altKey) {
        const tool = TOOL_BY_SHORTCUT.get(key)
        if (tool) store.setTool(tool)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])
}

function DataBadge({ dataset }: { dataset: Dataset }) {
  if (dataset.synthetic) {
    return (
      <Tooltip label="這是程式產生的合成資料，不是真實行情，只用於開發與介面驗收。任何結果都不代表市場表現。">
        <span
          tabIndex={0}
          data-testid="synthetic-badge"
          className="inline-flex h-6 items-center gap-1 rounded-sm border border-warning/40 bg-warning-soft px-1.5 text-[11px] font-medium text-warning"
        >
          <FlaskConical size={12} />
          合成資料 SYNTHETIC
        </span>
      </Tooltip>
    )
  }
  return (
    <Tooltip label={`真實歷史報價，來源 ${dataset.provider}。Exness 說明此資料僅供參考，不對應單一交易伺服器。`}>
      <span
        tabIndex={0}
        data-testid="provider-badge"
        className="inline-flex h-6 items-center gap-1 rounded-sm border border-border px-1.5 text-[11px] text-muted"
      >
        <Database size={12} />
        {dataset.provider} Tick History
      </span>
    </Tooltip>
  )
}

export function WorkspacePage() {
  useWorkspaceShortcuts()
  const width = useViewportWidth()
  const dual = width >= DUAL_CHART_MIN_WIDTH
  const theme = useTheme((s) => s.theme)
  const toggleTheme = useTheme((s) => s.toggle)
  const symbol = useWorkspace((s) => s.symbol)
  const setSymbol = useWorkspace((s) => s.setSymbol)
  const london = useWorkspace((s) => s.london)
  const newyork = useWorkspace((s) => s.newyork)
  const syncCrosshair = useWorkspace((s) => s.syncCrosshair)
  const dayMarkers = useWorkspace((s) => s.dayMarkers)
  const toggle = useWorkspace((s) => s.toggle)
  const candleScheme = useWorkspace((s) => s.candleScheme)
  const setCandleScheme = useWorkspace((s) => s.setCandleScheme)
  const maximized = useWorkspace((s) => s.maximized)
  const setMaximized = useWorkspace((s) => s.setMaximized)
  const activeTool = useDrawings((s) => s.activeTool)

  const instruments = useQuery({ queryKey: ['instruments'], queryFn: api.instruments })
  const datasets = useQuery({ queryKey: ['datasets'], queryFn: api.datasets })

  const instrument = instruments.data?.find((i) => i.symbol === symbol)
  // Real market data takes precedence; synthetic sets exist only for development and tests.
  const forSymbol = datasets.data?.filter((d) => d.symbol === symbol) ?? []
  const dataset = forSymbol.find((d) => !d.synthetic) ?? forSymbol[0]
  const visible: ChartId | null = dual ? maximized : (maximized ?? 'anchor')
  const tool = TOOLS.find((t) => t.id === activeTool)

  return (
    <div className="flex h-full flex-col">
      <header className="flex h-12 shrink-0 items-center gap-3 border-b border-border bg-surface px-3">
        <Logo />
        <div className="h-5 w-px bg-border" />
        <div role="radiogroup" aria-label="商品" className="flex rounded-md border border-border p-0.5">
          {SYMBOLS.map((s) => (
            <button
              key={s}
              type="button"
              role="radio"
              aria-checked={s === symbol}
              onClick={() => setSymbol(s)}
              data-testid={`symbol-${s}`}
              className={cn(
                'h-6 rounded-sm px-2 text-xs font-medium text-muted transition-colors duration-150 hover:text-text',
                s === symbol && 'bg-elevated text-text',
              )}
            >
              {s}
            </button>
          ))}
        </div>
        {dataset ? <DataBadge dataset={dataset} /> : null}
        <span className="ml-auto hidden text-xs text-faint md:inline">工作台原型 · M0</span>
        <IconButton label={theme === 'dark' ? '切換為淺色主題' : '切換為深色主題'} onClick={toggleTheme} data-testid="theme-toggle">
          {theme === 'dark' ? <Sun size={17} /> : <Moon size={17} />}
        </IconButton>
      </header>

      <div className="flex h-10 shrink-0 items-center gap-1 border-b border-border bg-surface px-2">
        <ToggleChip pressed={london} onPressedChange={() => toggle('london')} color="var(--london)" data-testid="toggle-london">
          London
        </ToggleChip>
        <ToggleChip pressed={newyork} onPressedChange={() => toggle('newyork')} color="var(--newyork)" data-testid="toggle-newyork">
          New York
        </ToggleChip>
        <div className="mx-1 h-4 w-px bg-border" />
        <ToggleChip pressed={syncCrosshair} onPressedChange={() => toggle('syncCrosshair')} data-testid="toggle-sync">
          十字線同步
        </ToggleChip>
        <ToggleChip pressed={dayMarkers} onPressedChange={() => toggle('dayMarkers')} color="var(--warning)" data-testid="toggle-markers">
          日高／日低標記
        </ToggleChip>
        {!dual ? (
          <div role="radiogroup" aria-label="顯示的圖表" className="ml-2 flex rounded-md border border-border p-0.5">
            {(['anchor', 'confirm'] as const).map((id) => (
              <button
                key={id}
                type="button"
                role="radio"
                aria-checked={visible === id}
                onClick={() => setMaximized(id)}
                className={cn('h-6 rounded-sm px-2 text-xs text-muted', visible === id && 'bg-elevated text-text')}
              >
                {id === 'anchor' ? '主週期' : '次週期'}
              </button>
            ))}
          </div>
        ) : null}
        <div className="mx-1 h-4 w-px bg-border" />
        <div role="radiogroup" aria-label="K 線配色" className="flex shrink-0 rounded-md border border-border p-0.5">
          {(
            [
              ['color', '紅綠'],
              ['mono', '黑白'],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="radio"
              aria-checked={candleScheme === id}
              onClick={() => setCandleScheme(id)}
              data-testid={`candles-${id}`}
              className={cn(
                'flex h-6 items-center gap-1.5 rounded-sm px-2 text-xs text-muted transition-colors duration-150 hover:text-text',
                candleScheme === id && 'bg-elevated text-text',
              )}
            >
              <CandleSwatch scheme={id} />
              {label}
            </button>
          ))}
        </div>
        <span aria-live="polite" className="ml-3 truncate text-xs text-accent">
          {tool && tool.id !== 'cursor' ? `${tool.label}：${tool.hint ?? ''}　Esc 取消` : ''}
        </span>
        <span className="ml-auto hidden shrink-0 text-xs text-faint lg:inline">時間以台北時間（UTC+8）顯示</span>
      </div>

      <div className="flex min-h-0 flex-1">
        <ToolRail />
        <main className="flex min-w-0 flex-1">
          {instruments.isError || datasets.isError ? (
            <CenterMessage
              title="無法載入資料"
              body={(instruments.error ?? datasets.error)?.message ?? ''}
              action={
                <Button
                  onClick={() => {
                    void instruments.refetch()
                    void datasets.refetch()
                  }}
                >
                  重試
                </Button>
              }
            />
          ) : instruments.isPending || datasets.isPending ? (
            <CenterMessage title="載入中…" body="" />
          ) : !instrument || !dataset ? (
            <CenterMessage
              title={`沒有 ${symbol} 的行情資料`}
              body="請管理者先以 CLI 匯入資料集（tactovyn data seed-synthetic 或 tactovyn data import）。"
            />
          ) : (
            <>
              <ChartPane
                chartId="anchor"
                dataset={dataset}
                instrument={instrument}
                hidden={visible === 'confirm'}
                canMaximize={dual}
              />
              <div className={cn('w-px shrink-0 bg-border', visible !== null && 'hidden')} />
              <ChartPane
                chartId="confirm"
                dataset={dataset}
                instrument={instrument}
                hidden={visible === 'anchor'}
                canMaximize={dual}
              />
            </>
          )}
        </main>
      </div>

      <footer className="tabular flex h-7 shrink-0 items-center gap-3 overflow-hidden border-t border-border bg-surface px-3 text-[11px] whitespace-nowrap text-muted">
        {dataset ? (
          <>
            <span data-testid="dataset-label">資料集：{dataset.label}</span>
            <span className="text-faint">
              {dateFormat.format(dataset.first_tick_utc_ms)} – {dateFormat.format(dataset.last_tick_utc_ms)}
            </span>
            <span className="text-faint">{dataset.tick_count.toLocaleString('en-US')} ticks</span>
            <span className={dataset.unexpected_gap_count ? 'text-warning' : 'text-faint'}>
              非預期缺口 {dataset.unexpected_gap_count}
            </span>
            <span className="ml-auto text-faint">K 線由 Bid 聚合 · {dataset.bar_calendar}</span>
          </>
        ) : null}
      </footer>
    </div>
  )
}

/** Two miniature candles showing what the scheme looks like. */
function CandleSwatch({ scheme }: { scheme: 'color' | 'mono' }) {
  const up = scheme === 'mono' ? 'var(--text)' : 'var(--profit)'
  const down = scheme === 'mono' ? 'var(--text)' : 'var(--loss)'
  return (
    <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
      <path d="M3 1v10" stroke={up} strokeWidth="1" />
      <rect x="1" y="3" width="4" height="6" fill={scheme === 'mono' ? 'var(--surface)' : up} stroke={up} />
      <path d="M9 1v10" stroke={down} strokeWidth="1" />
      <rect x="7" y="4" width="4" height="5" fill={down} stroke={down} />
    </svg>
  )
}

function CenterMessage({ title, body, action }: { title: string; body: string; action?: React.ReactNode }) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-2 px-6 text-center">
      <p className="text-[15px] font-medium text-text">{title}</p>
      {body ? <p className="max-w-md text-[13px] text-muted">{body}</p> : null}
      {action ? <div className="mt-2">{action}</div> : null}
    </div>
  )
}
