import { Check } from 'lucide-react'
import type { ReactNode } from 'react'
import { cn } from '@/shared/lib/cn'
import { Tooltip } from './Tooltip'

interface ToggleChipProps {
  pressed: boolean
  onPressedChange: (pressed: boolean) => void
  /** Token colour shown in the check box, e.g. `var(--london)`. */
  color?: string
  disabled?: boolean
  children: ReactNode
  /** Shown on hover: what the toggle does and where it applies. */
  hint?: ReactNode
  'data-testid'?: string
}

/** A labelled on/off control. State is shown by the check mark, not by colour alone. */
export function ToggleChip({ pressed, onPressedChange, color, disabled, children, hint, ...rest }: ToggleChipProps) {
  const button = (
    <button
      type="button"
      aria-pressed={pressed}
      disabled={disabled}
      onClick={() => onPressedChange(!pressed)}
      className={cn(
        'inline-flex h-7 shrink-0 items-center gap-1.5 rounded-md px-2 text-xs whitespace-nowrap transition-colors duration-150 hover:bg-hover disabled:pointer-events-none disabled:opacity-35',
        pressed ? 'text-text' : 'text-muted',
      )}
      {...rest}
    >
      <span
        className={cn(
          'flex size-3.5 shrink-0 items-center justify-center rounded-[3px] border',
          pressed ? 'border-transparent' : 'border-border-strong',
        )}
        style={pressed ? { backgroundColor: color ?? 'var(--accent)' } : undefined}
      >
        {pressed ? <Check size={11} strokeWidth={3} className="text-bg" /> : null}
      </span>
      {children}
    </button>
  )
  return hint ? <Tooltip label={hint}>{button}</Tooltip> : button
}
