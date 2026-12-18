/**
 * Tactovyn mark, redrawn as vector from the client's concept brand sheet.
 * Trademark/domain clearance is still open (blocker B4).
 */
export function LogoMark({ size = 22 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 40 40" aria-hidden="true" className="text-accent">
      <g fill="currentColor">
        <path d="M2 12 10 4h30l-8 8z" />
        <path d="M12 15h9v12L12 36z" />
        <path d="M24 15h8l-8 8z" />
      </g>
    </svg>
  )
}

export function Logo() {
  return (
    <span className="flex items-center gap-2">
      <LogoMark />
      <span className="text-[15px] font-semibold tracking-[-0.01em] text-text">Tactovyn</span>
    </span>
  )
}
