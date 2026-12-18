import type { ReactNode } from 'react'
import { cn } from '@/shared/lib/cn'

interface SegmentedProps<T extends string> {
  label: string
  value: T
  options: readonly { value: T; label: ReactNode; testId?: string }[]
  onChange: (value: T) => void
  size?: 'sm' | 'md'
  className?: string
}

/** One-of-many choice shown as adjoining buttons. */
export function Segmented<T extends string>({ label, value, options, onChange, size = 'sm', className }: SegmentedProps<T>) {
  return (
    <div role="radiogroup" aria-label={label} className={cn('flex shrink-0 rounded-md border border-border p-0.5', className)}>
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          role="radio"
          aria-checked={option.value === value}
          onClick={() => onChange(option.value)}
          data-testid={option.testId}
          className={cn(
            'flex flex-1 items-center justify-center gap-1.5 rounded-sm px-2 text-muted transition-colors duration-150 hover:text-text',
            size === 'sm' ? 'h-6 text-xs' : 'h-8 px-2 text-[13px] whitespace-nowrap',
            option.value === value && 'bg-elevated font-medium text-text',
          )}
        >
          {option.label}
        </button>
      ))}
    </div>
  )
}
