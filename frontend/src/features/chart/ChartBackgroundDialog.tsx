import * as Dialog from '@radix-ui/react-dialog'
import { Check } from 'lucide-react'
import { useState } from 'react'
import { cn } from '@/shared/lib/cn'
import { Button } from '@/shared/ui/Button'
import { controlClass } from '@/shared/ui/controlClass'
import { CHART_BACKGROUNDS, inkOn, parseColor, useChartBackground } from './chartBackground'

function Swatch({ color, name, selected, onSelect }: { color: string; name: string; selected: boolean; onSelect: () => void }) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      aria-label={name}
      title={name}
      onClick={onSelect}
      data-testid={`chart-bg-${color.slice(1)}`}
      className={cn(
        'flex h-9 items-center justify-center rounded-md border border-border-strong',
        selected && 'ring-2 ring-accent ring-offset-2 ring-offset-surface',
      )}
      style={{ backgroundColor: color, color: inkOn(color) === 'dark' ? '#ffffff' : '#161b24' }}
    >
      {selected ? <Check size={15} strokeWidth={2.5} /> : null}
    </button>
  )
}

/** Any colour: the system's picker, or its code typed in. */
function CustomColor({ color, onChange }: { color: string; onChange: (color: string) => void }) {
  /** What is being typed; null while the field simply shows the colour in use. */
  const [draft, setDraft] = useState<string | null>(null)
  const invalid = draft !== null && parseColor(draft) === null
  return (
    <div>
      <div className="flex items-center gap-2">
        <input
          type="color"
          aria-label="挑選自訂顏色"
          value={color}
          onChange={(e) => {
            setDraft(null)
            onChange(e.target.value)
          }}
          data-testid="chart-bg-picker"
          className="h-9 w-14 shrink-0 cursor-pointer rounded-md border border-border-strong bg-surface p-1"
        />
        <input
          type="text"
          aria-label="顏色代碼"
          aria-invalid={invalid}
          spellCheck={false}
          maxLength={7}
          value={draft ?? color.toUpperCase()}
          onChange={(e) => {
            setDraft(e.target.value)
            // Three digits may be the start of six, so they wait until the field is left.
            const parsed = parseColor(e.target.value)
            if (parsed && e.target.value.replace('#', '').trim().length === 6) onChange(parsed)
          }}
          onBlur={() => {
            const parsed = parseColor(draft)
            if (parsed) onChange(parsed)
            setDraft(null)
          }}
          onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()}
          data-testid="chart-bg-hex"
          className={cn(controlClass, 'tabular w-28')}
        />
      </div>
      {invalid ? <p className="mt-1.5 text-xs text-warning">請輸入六位色碼，例如 #1E222D。</p> : null}
    </div>
  )
}

/** The box beside the candle colours: shows the charts' background and opens its dialog. */
export function ChartBackgroundButton({ size = 'sm' }: { size?: 'sm' | 'md' }) {
  const background = useChartBackground((s) => s.background)
  const setBackground = useChartBackground((s) => s.setBackground)
  const themeBackground = 'var(--bg)'
  return (
    <Dialog.Root>
      <Dialog.Trigger asChild>
        <button
          type="button"
          aria-label="圖表背景顏色"
          data-testid="chart-bg-open"
          className={cn(
            'flex shrink-0 items-center gap-1.5 rounded-md border border-border px-2 whitespace-nowrap text-muted transition-colors duration-150 hover:bg-hover hover:text-text',
            size === 'sm' ? 'h-[30px] text-xs' : 'h-[38px] text-[13px]',
          )}
        >
          <span className="size-3.5 rounded-[3px] border border-border-strong" style={{ backgroundColor: background ?? themeBackground }} />
          背景
        </button>
      </Dialog.Trigger>
      <Dialog.Portal>
        {/* Not dimmed: the charts behind are the preview. */}
        <Dialog.Overlay className="fixed inset-0 z-40" />
        <Dialog.Content
          className="fixed top-1/2 left-1/2 z-50 w-[min(360px,calc(100vw-32px))] -translate-x-1/2 -translate-y-1/2 rounded-lg border border-border-strong bg-surface p-5 shadow-pop"
          data-testid="chart-bg-dialog"
        >
          <Dialog.Title className="text-[15px] font-semibold text-text">圖表背景顏色</Dialog.Title>
          <Dialog.Description className="mt-1 text-xs text-muted">
            立即套用到所有圖表，並存在這台電腦。
          </Dialog.Description>
          <div role="radiogroup" aria-label="常用顏色" className="mt-4 grid grid-cols-6 gap-2.5">
            {CHART_BACKGROUNDS.map(({ color, name }) => (
              <Swatch key={color} color={color} name={name} selected={color === background} onSelect={() => setBackground(color)} />
            ))}
          </div>
          <p className="mt-4 mb-2 text-xs text-muted">自訂顏色</p>
          <CustomColor color={background ?? currentThemeBackground()} onChange={setBackground} />
          <div className="mt-5 flex justify-between gap-2">
            <Button variant="ghost" disabled={background === null} onClick={() => setBackground(null)} data-testid="chart-bg-reset">
              恢復預設
            </Button>
            <Dialog.Close asChild>
              <Button variant="primary">完成</Button>
            </Dialog.Close>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

function currentThemeBackground(): string {
  return parseColor(getComputedStyle(document.documentElement).getPropertyValue('--bg')) ?? '#000000'
}
