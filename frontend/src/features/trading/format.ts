/** Display helpers for money and prices. Amounts stay decimal strings until shown. */

const money = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

/** `1234.5` → `1,234.50` */
export function formatMoney(value: string | null | undefined): string {
  if (value === null || value === undefined) return '—'
  const number = Number(value)
  return Number.isFinite(number) ? money.format(number) : '—'
}

/** `12.3` → `+12.30`, `-4` → `−4.00`, zero has no sign. */
export function formatSignedMoney(value: string | null | undefined): string {
  if (value === null || value === undefined) return '—'
  const number = Number(value)
  if (!Number.isFinite(number)) return '—'
  const text = money.format(Math.abs(number))
  if (Number(text.replace(/,/g, '')) === 0) return text
  return `${number > 0 ? '+' : '−'}${text}`
}

export function formatSigned(value: string | null | undefined, suffix = ''): string {
  if (value === null || value === undefined) return '—'
  const number = Number(value)
  if (!Number.isFinite(number)) return '—'
  if (number === 0) return `${value.replace('-', '')}${suffix}`
  return `${number > 0 ? '+' : '−'}${value.replace('-', '')}${suffix}`
}

/** Tailwind colour class for a profit or loss; zero and unknown stay neutral. */
export function pnlClass(value: string | null | undefined): string {
  const number = Number(value ?? 0)
  if (number > 0) return 'text-profit'
  if (number < 0) return 'text-loss'
  return 'text-text'
}

/** True when the text is a positive decimal number with at most `digits` decimals. */
export function isPrice(text: string, digits: number): boolean {
  const match = /^\d+(?:\.(\d+))?$/.exec(text.trim())
  return match !== null && (match[1]?.length ?? 0) <= digits && Number(text) > 0
}

/** Round a chart coordinate to the instrument's price grid, as text. */
export function toPriceText(value: number, digits: number): string {
  return value.toFixed(digits)
}
