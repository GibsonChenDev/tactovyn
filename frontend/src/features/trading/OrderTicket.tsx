import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Crosshair, X } from 'lucide-react'
import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react'
import { api, type BacktestSession, type Instrument, type OrderDraft, type OrderType, type Side } from '@/shared/api/client'
import { cn } from '@/shared/lib/cn'
import { formatDateTime } from '@/shared/lib/time'
import { Button } from '@/shared/ui/Button'
import { controlClass } from '@/shared/ui/controlClass'
import { IconButton } from '@/shared/ui/IconButton'
import { Segmented } from '@/shared/ui/Segmented'
import { formatMoney, isPrice, toPriceText } from './format'
import { useTradingUi, type DraftLine } from './tradingStore'
import type { TradingApi } from './useTrading'

interface OrderTicketProps {
  session: BacktestSession
  instrument: Instrument
  trading: TradingApi
  /** Shown over the charts with its own close button, on narrow screens. */
  floating?: boolean
}

function useDebounced<T>(value: T, ms: number): T {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), ms)
    return () => clearTimeout(timer)
  }, [value, ms])
  return settled
}

interface PriceFieldProps {
  label: string
  value: string
  onChange: (value: string) => void
  digits: number
  note?: ReactNode
  testId: string
  disabled?: boolean
}

/** A price input with a button to take the price from a click on a chart. */
function PriceField({ label, value, onChange, digits, note, testId, disabled }: PriceFieldProps) {
  const id = useId()
  const picking = useTradingUi((s) => s.pricePick?.label === label)
  const invalid = value.trim() !== '' && !isPrice(value, digits)
  // The price may be typed over while a pick is waiting; undoing it goes back to what was there last.
  const valueRef = useRef(value)
  useEffect(() => {
    valueRef.current = value
  })
  // A pick must not outlive its field, as when the order type changes away from a limit order.
  useEffect(
    () => () => {
      const ui = useTradingUi.getState()
      if (ui.pricePick?.label === label) ui.cancelPricePick()
    },
    [label],
  )
  const startPick = () => {
    let before = ''
    useTradingUi.getState().startPricePick({
      label,
      onPick: (price) => {
        before = valueRef.current
        onChange(toPriceText(price, digits))
      },
      undo: () => onChange(before),
    })
  }
  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-baseline justify-between">
        <label htmlFor={id} className="text-xs font-medium text-muted">
          {label}
        </label>
        <span className="tabular text-[11px] text-faint" data-testid={`${testId}-note`}>
          {invalid ? <span className="text-loss">最多 {digits} 位小數</span> : note}
        </span>
      </div>
      <div className="flex gap-1">
        <div className="relative min-w-0 flex-1">
          <input
            id={id}
            type="text"
            inputMode="decimal"
            autoComplete="off"
            spellCheck={false}
            placeholder={(0).toFixed(digits)}
            value={value}
            disabled={disabled}
            aria-invalid={invalid || undefined}
            onChange={(event) => onChange(event.target.value.trim())}
            className={cn(controlClass, 'tabular h-8 min-w-0 pr-6 pl-2')}
            data-testid={testId}
          />
          {value !== '' && !disabled ? (
            <button
              type="button"
              aria-label={`清除${label}`}
              title={`清除${label}`}
              onClick={() => onChange('')}
              data-testid={`${testId}-clear`}
              className="absolute inset-y-0 right-0 flex w-6 items-center justify-center rounded-r-md text-faint transition-colors duration-150 hover:text-text"
            >
              <X size={13} />
            </button>
          ) : null}
        </div>
        <IconButton
          label={picking ? `取消選取${label}` : `在圖表上點選${label}`}
          pressed={picking}
          disabled={disabled}
          className="size-8 shrink-0 border border-border-strong"
          data-testid={`${testId}-pick`}
          onClick={() => (picking ? useTradingUi.getState().cancelPricePick() : startPick())}
        >
          <Crosshair size={15} />
        </IconButton>
      </div>
    </div>
  )
}

function Row({ label, children, testId }: { label: string; children: ReactNode; testId?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-[3px]">
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="tabular text-right text-xs text-text" data-testid={testId}>
        {children}
      </dd>
    </div>
  )
}

/** The simulated order form. Sizing and every check come from the server's preview. */
export function OrderTicket({ session, instrument, trading, floating = false }: OrderTicketProps) {
  const digits = instrument.price_digits
  const [side, setSide] = useState<Side>('BUY')
  const [type, setType] = useState<OrderType>('MARKET')
  const [limit, setLimit] = useState('')
  const [sl, setSl] = useState('')
  const [tp, setTp] = useState('')
  const [lots, setLots] = useState('')
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null)

  // A message about an order only describes the moment it was sent.
  const [resultAt, setResultAt] = useState(session.cursor_utc_ms)
  if (result && resultAt !== session.cursor_utc_ms) setResult(null)

  const quote = trading.data?.quote ?? null
  const account = trading.data?.account
  const completed = session.state === 'COMPLETED'
  const lotsValid = lots === '' || (/^\d+(\.\d{1,2})?$/.test(lots) && Number(lots) > 0)
  const complete = isPrice(sl, digits) && isPrice(tp, digits) && (type === 'MARKET' || isPrice(limit, digits)) && lotsValid

  const draft = useMemo<OrderDraft | null>(
    () =>
      complete
        ? { side, type, limit_price: type === 'LIMIT' ? limit : null, sl_price: sl, tp_price: tp, lots: lots === '' ? null : lots }
        : null,
    [complete, side, type, limit, sl, tp, lots],
  )
  const settledDraft = useDebounced(draft, 200)
  const preview = useQuery({
    // The revision and position are part of the key: a new quote means a new answer.
    queryKey: ['order-preview', session.id, session.revision, session.cursor_utc_ms, settledDraft],
    queryFn: () => api.previewOrder(session.id, settledDraft!),
    enabled: settledDraft !== null && !completed,
    placeholderData: keepPreviousData,
    staleTime: 0,
    gcTime: 0,
  })
  // Only an answer for exactly what is on screen may enable the button.
  const current = draft !== null && draft === settledDraft && !preview.isPlaceholderData ? preview.data : undefined
  const shown = draft !== null ? preview.data : undefined
  const sizing = shown?.preview ?? null
  const rejection = shown?.rejection ?? null

  const edit = <T,>(setter: (value: T) => void) => (value: T) => {
    useTradingUi.getState().forgetPick()
    setResult(null)
    setter(value)
  }

  // Show the levels being typed on the charts, each with a way to take it off again.
  useEffect(() => {
    const lines: DraftLine[] = []
    if (type === 'LIMIT' && isPrice(limit, digits)) lines.push({ kind: 'limit', price: Number(limit), clear: () => edit(setLimit)('') })
    if (isPrice(sl, digits)) lines.push({ kind: 'sl', price: Number(sl), clear: () => edit(setSl)('') })
    if (isPrice(tp, digits)) lines.push({ kind: 'tp', price: Number(tp), clear: () => edit(setTp)('') })
    useTradingUi.getState().setDraftLines(completed ? [] : lines)
  }, [type, limit, sl, tp, digits, completed])
  useEffect(
    () => () => {
      useTradingUi.getState().setDraftLines([])
      useTradingUi.getState().cancelPricePick()
      useTradingUi.getState().forgetPick()
    },
    [],
  )

  const emptyForm = () => {
    useTradingUi.getState().forgetPick()
    setSl('')
    setTp('')
    setLimit('')
    setLots('')
  }

  const submit = async () => {
    if (!draft || !current?.preview) return
    const outcome = await trading.submit(draft)
    if (outcome.ok) {
      const placed = outcome.trading.orders.reduce((a, b) => (b.id > a.id ? b : a))
      setResultAt(outcome.session.cursor_utc_ms)
      setResult({
        ok: true,
        text:
          placed.type === 'MARKET'
            ? `委託 #${placed.id} 已送出，會在下一筆報價成交。`
            : `限價委託 #${placed.id} 已掛出，價格到達時成交。`,
      })
      emptyForm()
    } else {
      // The form is kept so the order can be corrected or sent again.
      setResultAt(session.cursor_utc_ms)
      setResult({ ok: false, text: outcome.message })
    }
  }

  const filled = limit !== '' || sl !== '' || tp !== '' || lots !== ''
  const reference = quote ? (side === 'BUY' ? quote.ask : quote.bid) : null
  const riskAfterPct = sizing?.open_risk_after_pct
  const stacked = account && riskAfterPct && Number(riskAfterPct) > Number(account.risk_pct) * 2
  const sideWord = side === 'BUY' ? '買入' : '賣出'

  return (
    <form
      className="flex h-full flex-col"
      data-testid="order-ticket"
      onSubmit={(event) => {
        event.preventDefault()
        void submit()
      }}
    >
      <header className="flex h-9 shrink-0 items-center justify-between border-b border-border px-3">
        <h2 className="text-[13px] font-semibold text-text">模擬下單</h2>
        {floating ? null : <span className="text-[11px] text-faint">歷史行情模擬 · 非真實交易</span>}
      </header>

      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-3 py-3">
        <div className="grid grid-cols-3 rounded-md border border-border bg-bg text-center" data-testid="ticket-quote">
          {(
            [
              ['Bid', quote?.bid, 'quote-bid'],
              ['Ask', quote?.ask, 'quote-ask'],
              ['點差', quote ? `${quote.spread_pips} pips` : undefined, 'quote-spread'],
            ] as const
          ).map(([label, value, testId]) => (
            <div key={label} className="flex flex-col gap-0.5 border-l border-border py-1.5 first:border-l-0">
              <span className="text-[11px] text-faint">{label}</span>
              <span className="tabular text-[13px] font-medium text-text" data-testid={testId}>
                {value ?? '—'}
              </span>
            </div>
          ))}
        </div>
        <p className="-mt-2 text-[11px] text-faint" data-testid="quote-time">
          {quote ? `回放位置前的最後一筆報價：${formatDateTime(quote.ts_utc_ms)}` : '這個位置之前還沒有任何報價。'}
        </p>

        <div className="grid grid-cols-[3fr_2fr] gap-2">
          <Segmented
            label="方向"
            size="md"
            value={side}
            onChange={edit(setSide)}
            options={[
              { value: 'BUY', label: '買入', testId: 'side-buy' },
              { value: 'SELL', label: '賣出', testId: 'side-sell' },
            ]}
          />
          <Segmented
            label="委託類型"
            size="md"
            value={type}
            onChange={edit(setType)}
            options={[
              { value: 'MARKET', label: '市價', testId: 'type-market' },
              { value: 'LIMIT', label: '限價', testId: 'type-limit' },
            ]}
          />
        </div>

        <div className="grid grid-cols-2 gap-x-2 gap-y-2.5">
          {type === 'MARKET' ? (
            <div className="flex flex-col gap-1">
              <div className="flex items-baseline justify-between">
                <span className="text-xs font-medium text-muted">參考進場價</span>
                <span className="text-[11px] text-faint">{side === 'BUY' ? 'Ask' : 'Bid'}</span>
              </div>
              <output className={cn(controlClass, 'tabular flex h-8 items-center border-border bg-transparent text-muted')} data-testid="reference-entry">
                {reference ?? '—'}
              </output>
            </div>
          ) : (
            <PriceField
              label="限價"
              value={limit}
              onChange={edit(setLimit)}
              digits={digits}
              disabled={completed}
              note={side === 'BUY' ? '低於 Ask' : '高於 Bid'}
              testId="limit-price"
            />
          )}
          <div className="flex flex-col gap-1">
            <div className="flex items-baseline justify-between">
              <label htmlFor="ticket-lots" className="text-xs font-medium text-muted">
                手數
              </label>
              <span className="tabular text-[11px] text-faint" data-testid="lots-note">
                {!lotsValid ? <span className="text-loss">單位 {instrument.volume_step}</span> : sizing ? `上限 ${sizing.max_lots}` : '可留空'}
              </span>
            </div>
            <input
              id="ticket-lots"
              type="text"
              inputMode="decimal"
              autoComplete="off"
              placeholder={sizing && lots === '' ? `自動 ${sizing.lots}` : '自動'}
              value={lots}
              disabled={completed}
              aria-invalid={!lotsValid || undefined}
              onChange={(event) => edit(setLots)(event.target.value.trim())}
              className={cn(controlClass, 'tabular h-8')}
              data-testid="lots"
            />
          </div>
          <PriceField
            label="停損價"
            value={sl}
            onChange={edit(setSl)}
            digits={digits}
            disabled={completed}
            note={sizing ? `${sizing.stop_pips} pips` : '必填'}
            testId="sl-price"
          />
          <PriceField
            label="停利價"
            value={tp}
            onChange={edit(setTp)}
            digits={digits}
            disabled={completed}
            note={sizing ? `${sizing.target_pips} pips` : '必填'}
            testId="tp-price"
          />
        </div>
        <p className="-mt-1.5 text-[11px] text-faint">
          {type === 'MARKET' ? '市價單在下一筆報價成交。' : '限價單在價格到達後成交。'}按準星可在圖表上點選價格。
        </p>

        <dl className="rounded-md border border-border bg-bg px-2.5 py-1.5" data-testid="ticket-summary" data-ready={current?.preview ? 'true' : 'false'}>
          <Row label={`風險預算（餘額的 ${account?.risk_pct ?? '—'}%）`} testId="summary-budget">
            {account ? formatMoney(account.risk_budget) : '—'}
          </Row>
          <Row label="下單手數" testId="summary-lots">
            {sizing ? `${sizing.lots} 手` : '—'}
          </Row>
          <Row label="計畫風險" testId="summary-risk">
            {sizing ? <span className="text-loss">−{formatMoney(sizing.planned_risk)}</span> : '—'}
          </Row>
          <Row label="預期獲利" testId="summary-reward">
            {sizing ? <span className="text-profit">+{formatMoney(sizing.planned_reward)}</span> : '—'}
          </Row>
          <Row label="風險報酬比" testId="summary-rr">
            {sizing ? `1 : ${sizing.reward_to_risk}` : '—'}
          </Row>
          <Row label="所需保證金" testId="summary-margin">
            {sizing ? formatMoney(sizing.margin) : '—'}
          </Row>
          <Row label="下單後可用保證金" testId="summary-free-after">
            {sizing ? formatMoney(sizing.free_margin_after) : '—'}
          </Row>
          <Row label="下單後持倉風險" testId="summary-open-risk">
            {sizing ? (
              <span className={stacked ? 'text-warning' : undefined}>
                {formatMoney(sizing.open_risk_after)}
                {riskAfterPct ? `（${riskAfterPct}%）` : ''}
              </span>
            ) : (
              '—'
            )}
          </Row>
        </dl>

        {stacked ? (
          <p className="text-[11px] leading-relaxed text-warning" data-testid="risk-stack-note">
            加上這筆後，所有持倉同時停損的計畫虧損為餘額的 {riskAfterPct}%。這是提醒，不是限制。
          </p>
        ) : null}
        {rejection ? (
          <p role="alert" className="text-xs leading-relaxed text-loss" data-testid="ticket-rejection" data-code={rejection.code}>
            {rejection.message}
          </p>
        ) : null}
        {preview.isError && draft ? (
          <p role="alert" className="text-xs text-warning" data-testid="ticket-preview-error">
            無法取得試算：{preview.error.message}
          </p>
        ) : null}
        {completed ? (
          <p className="text-xs text-muted" data-testid="ticket-completed">
            這個回測已到達迄日，無法再下單。
          </p>
        ) : null}
      </div>

      <footer className="flex shrink-0 flex-col gap-2 border-t border-border px-3 py-3">
        {result ? (
          <p
            role={result.ok ? 'status' : 'alert'}
            className={cn('text-xs leading-relaxed', result.ok ? 'text-muted' : 'text-loss')}
            data-testid="ticket-result"
            data-ok={result.ok}
          >
            {result.text}
          </p>
        ) : null}
        <div className="flex gap-2">
          <Button
            className="h-10 px-3"
            disabled={!filled || trading.busy || completed}
            title="清空限價、停損、停利與手數"
            data-testid="clear-ticket"
            onClick={() => {
              useTradingUi.getState().cancelPricePick()
              setResult(null)
              emptyForm()
            }}
          >
            清除
          </Button>
          <button
            type="submit"
            disabled={!current?.preview || trading.busy || completed}
            data-testid="submit-order"
            className={cn(
              'tabular inline-flex h-10 min-w-0 flex-1 items-center justify-center rounded-md text-[13px] font-semibold transition-colors duration-150',
              'disabled:pointer-events-none disabled:opacity-40',
              side === 'BUY' ? 'bg-profit text-bg hover:bg-profit/85' : 'bg-loss text-bg hover:bg-loss/85',
            )}
          >
            {trading.busy ? '送出中…' : `模擬${sideWord}${current?.preview ? ` ${current.preview.lots} 手` : ''}`}
          </button>
        </div>
        <p className="text-[11px] leading-relaxed text-faint">
          {completed ? '期末仍未平倉的交易不會被強制平倉，也不計入績效。' : draft ? '成交價以歷史報價為準，可能與參考價不同。' : '填入停損與停利後，會顯示手數與風險試算。'}
        </p>
      </footer>
    </form>
  )
}
