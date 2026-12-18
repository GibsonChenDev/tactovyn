import type { ReactNode } from 'react'
import { cn } from '@/shared/lib/cn'

interface PageStateProps {
  icon?: ReactNode
  title: string
  body?: ReactNode
  action?: ReactNode
  className?: string
}

/** Centred message for empty, loading and error states. */
export function PageState({ icon, title, body, action, className }: PageStateProps) {
  return (
    <div className={cn('flex flex-1 flex-col items-center justify-center gap-2 px-6 py-12 text-center', className)}>
      {icon ? <div className="mb-1 text-faint">{icon}</div> : null}
      <p className="text-[15px] font-medium text-text">{title}</p>
      {body ? <div className="max-w-md text-[13px] leading-relaxed text-muted">{body}</div> : null}
      {action ? <div className="mt-3">{action}</div> : null}
    </div>
  )
}
