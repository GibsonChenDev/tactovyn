import { cn } from '@/shared/lib/cn'

/** Shared look of text inputs and selects. */
export const controlClass = cn(
  'h-9 w-full rounded-md border border-border-strong bg-bg px-2.5 text-[13px] text-text',
  'transition-colors duration-150 placeholder:text-faint hover:border-muted/60',
  'disabled:cursor-not-allowed disabled:opacity-50',
  'aria-[invalid=true]:border-loss',
)
