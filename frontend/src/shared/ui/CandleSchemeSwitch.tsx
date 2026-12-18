import type { CandleScheme } from '@/features/chart/palette'
import { Segmented } from './Segmented'

/** Two miniature candles showing what the scheme looks like. */
function CandleSwatch({ scheme }: { scheme: CandleScheme }) {
  const up = scheme === 'mono' ? 'var(--text)' : 'var(--profit)'
  const down = scheme === 'mono' ? 'var(--text)' : 'var(--loss)'
  return (
    <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
      <path d="M3 1v10" stroke={up} strokeWidth="1" />
      <rect x="1" y="3" width="4" height="6" fill={scheme === 'mono' ? 'var(--surface)' : up} stroke={up} />
      <path d="M9 1v10" stroke={down} strokeWidth="1" />
      <rect x="7" y="4" width="4" height="5" fill={down} stroke={down} />
    </svg>
  )
}

interface Props {
  value: CandleScheme
  onChange: (scheme: CandleScheme) => void
  size?: 'sm' | 'md'
}

export function CandleSchemeSwitch({ value, onChange, size }: Props) {
  return (
    <Segmented
      label="K 線配色"
      value={value}
      onChange={onChange}
      size={size}
      options={[
        { value: 'color', label: (<><CandleSwatch scheme="color" />紅綠</>), testId: 'candles-color' },
        { value: 'mono', label: (<><CandleSwatch scheme="mono" />黑白</>), testId: 'candles-mono' },
      ]}
    />
  )
}
