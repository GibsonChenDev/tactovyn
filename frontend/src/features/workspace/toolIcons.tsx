/** Icons for tools Lucide has no glyph for; same 24-unit grid and stroke as Lucide. */

interface IconProps {
  size?: number
}

function Svg({ size = 18, children }: IconProps & { children: React.ReactNode }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {children}
    </svg>
  )
}

export function FibRetracementIcon({ size }: IconProps) {
  return (
    <Svg size={size}>
      <path d="M4 5h16M4 10h16M4 14h16M4 19h16" />
    </Svg>
  )
}

export function FibExtensionIcon({ size }: IconProps) {
  return (
    <Svg size={size}>
      <path d="M3 19 9 9l4 5" />
      <path d="M13 14h8M13 9h8M13 4h8" />
    </Svg>
  )
}

export function ChannelIcon({ size }: IconProps) {
  return (
    <Svg size={size}>
      <path d="M3 14 17 4M7 20 21 10" />
    </Svg>
  )
}
