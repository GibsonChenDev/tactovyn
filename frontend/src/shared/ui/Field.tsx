import { useId, type ReactNode } from 'react'
import { cn } from '@/shared/lib/cn'

interface FieldProps {
  label: string
  hint?: ReactNode
  error?: string
  className?: string
  /** Receives the ids that tie the control to its label and messages. */
  children: (control: { id: string; 'aria-describedby'?: string; 'aria-invalid'?: boolean }) => ReactNode
}

/** A labelled form control. The error replaces the hint and is announced to assistive tech. */
export function Field({ label, hint, error, className, children }: FieldProps) {
  const id = useId()
  const messageId = `${id}-message`
  const message = error ?? hint
  return (
    <div className={cn('flex min-w-0 flex-col gap-1.5', className)}>
      <label htmlFor={id} className="text-xs font-medium text-muted">
        {label}
      </label>
      {children({
        id,
        'aria-describedby': message ? messageId : undefined,
        'aria-invalid': error ? true : undefined,
      })}
      {message ? (
        <p id={messageId} role={error ? 'alert' : undefined} className={cn('text-xs', error ? 'text-loss' : 'text-faint')}>
          {message}
        </p>
      ) : null}
    </div>
  )
}
