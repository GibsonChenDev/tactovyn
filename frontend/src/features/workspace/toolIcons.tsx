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

export function PathIcon({ size }: IconProps) {
  return (
    <Svg size={size}>
      <path d="m4.8 15.5 3.4-7M10.4 8.4l3.4 5.2M16.2 13.4l3-6.8" />
      <circle cx="4" cy="17.4" r="1.8" />
      <circle cx="9.2" cy="6.7" r="1.8" />
      <circle cx="15" cy="15.3" r="1.8" />
      <circle cx="20" cy="4.8" r="1.8" />
    </Svg>
  )
}

export function LongPositionIcon({ size }: IconProps) {
  return (
    <Svg size={size}>
      <rect x="4" y="4" width="16" height="9" rx="1" />
      <path d="M4 17h16M4 20h16" strokeOpacity={0.5} />
      <path d="m9 10 3-3 3 3" />
    </Svg>
  )
}

export function ShortPositionIcon({ size }: IconProps) {
  return (
    <Svg size={size}>
      <path d="M4 4h16M4 7h16" strokeOpacity={0.5} />
      <rect x="4" y="11" width="16" height="9" rx="1" />
      <path d="m9 14 3 3 3-3" />
    </Svg>
  )
}
