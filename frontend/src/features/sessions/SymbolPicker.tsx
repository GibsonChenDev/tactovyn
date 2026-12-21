import * as Popover from '@radix-ui/react-popover'
import { Check, ChevronDown, TriangleAlert } from 'lucide-react'
import { useRef, useState, type KeyboardEvent } from 'react'
import type { Instrument } from '@/shared/api/client'
import { cn } from '@/shared/lib/cn'
import { CATEGORY_LABEL, availabilityText, groupInstruments, holesOf } from '@/shared/lib/instruments'
import { controlClass } from '@/shared/ui/controlClass'

interface SymbolPickerProps {
  id: string
  instruments: Instrument[]
  value: string
  onChange: (instrument: Instrument) => void
  /** What to say instead of the Exness months for a symbol, or why it cannot be chosen. */
  describe?: (instrument: Instrument) => { text: string; disabled?: boolean } | undefined
}

export function CategoryBadge({ category, className }: { category: Instrument['category']; className?: string }) {
  return (
    <span
      data-testid="symbol-category"
      data-category={category}
      className={cn(
        'inline-flex h-5 shrink-0 items-center rounded-sm border px-1.5 text-[11px] font-medium whitespace-nowrap',
        category === 'CRYPTO' && 'border-accent/40 bg-accent-soft text-accent',
        category === 'FUTURES' && 'border-london/40 bg-london/10 text-london',
        (category === 'FOREX' || category === 'METAL') && 'border-border-strong text-muted',
        className,
      )}
    >
      {CATEGORY_LABEL[category]}
    </span>
  )
}

/** Choose an instrument from a list grouped by kind (外匯、貴金屬、虛擬貨幣、期貨). Each row
 * says what the symbol is and which months can be backtested, before it is chosen. */
export function SymbolPicker({ id, instruments, value, onChange, describe }: SymbolPickerProps) {
  const [open, setOpen] = useState(false)
  const list = useRef<HTMLDivElement>(null)
  const selected = instruments.find((i) => i.symbol === value)

  const move = (event: KeyboardEvent<HTMLDivElement>) => {
    const keys: Record<string, number> = { ArrowDown: 1, ArrowUp: -1 }
    const step = keys[event.key]
    if (!step || !list.current) return
    event.preventDefault()
    const options = [...list.current.querySelectorAll<HTMLButtonElement>('[role="option"]:not(:disabled)')]
    const next = options[(options.indexOf(document.activeElement as HTMLButtonElement) + step + options.length) % options.length]
    next?.focus()
  }

  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger asChild>
        <button
          id={id}
          type="button"
          aria-haspopup="listbox"
          data-testid="form-symbol"
          data-value={value}
          className={cn(controlClass, 'flex items-center gap-2 text-left')}
        >
          <span className="tabular font-semibold text-text">{value}</span>
          {selected ? (
            <>
              <span className="min-w-0 flex-1 truncate text-muted">{selected.name}</span>
              <CategoryBadge category={selected.category} />
            </>
          ) : (
            <span className="flex-1" />
          )}
          <ChevronDown size={15} className="shrink-0 text-muted" />
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          align="start"
          sideOffset={4}
          onOpenAutoFocus={(event) => {
            event.preventDefault()
            list.current?.querySelector<HTMLButtonElement>('[aria-selected="true"]')?.focus()
          }}
          className="z-[60] w-[min(532px,calc(100vw-24px))] rounded-lg border border-border-strong bg-surface shadow-pop"
        >
          <div ref={list} role="listbox" aria-label="商品" onKeyDown={move} className="max-h-[min(440px,calc(100vh-160px))] overflow-y-auto p-1.5" data-testid="symbol-list">
            {groupInstruments(instruments).map((group) => (
              <div key={group.category} role="group" aria-label={group.label} data-testid={`symbol-group-${group.category}`}>
                <p className="flex items-center gap-2 px-2 pt-2 pb-1 text-[11px] font-medium text-faint">
                  {group.label}
                  <span className="h-px flex-1 bg-border" />
                </p>
                {group.instruments.map((instrument) => {
                  const note = describe?.(instrument)
                  const hole = !note && holesOf(instrument.data_spans).length > 0
                  const active = instrument.symbol === value
                  return (
                    <button
                      key={instrument.symbol}
                      type="button"
                      role="option"
                      aria-selected={active}
                      disabled={note?.disabled}
                      data-testid={`form-symbol-${instrument.symbol}`}
                      onClick={() => {
                        onChange(instrument)
                        setOpen(false)
                      }}
                      className={cn(
                        'grid w-full grid-cols-[16px_68px_minmax(0,1fr)_auto] items-center gap-2 rounded-md px-2 py-1.5 text-left text-[13px]',
                        'hover:bg-hover focus-visible:bg-hover disabled:cursor-not-allowed disabled:opacity-45 disabled:hover:bg-transparent',
                        active && 'bg-accent-soft',
                      )}
                    >
                      <Check size={14} className={cn('text-accent', !active && 'invisible')} />
                      <span className="tabular font-semibold text-text">{instrument.symbol}</span>
                      <span className="truncate text-muted">{instrument.name}</span>
                      <span className={cn('tabular flex items-center gap-1 text-xs whitespace-nowrap', hole ? 'text-warning' : 'text-faint')} data-testid={`symbol-data-${instrument.symbol}`}>
                        {hole ? <TriangleAlert size={12} /> : null}
                        {note?.text ?? availabilityText(instrument.data_spans)}
                      </span>
                    </button>
                  )
                })}
              </div>
            ))}
          </div>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}
