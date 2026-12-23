import * as Dialog from '@radix-ui/react-dialog'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ChevronRight, Hand, Info, TriangleAlert, Workflow, X } from 'lucide-react'
import { useMemo, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import type { Timeframe } from '@/features/chart/timeframes'
import { api, type Dataset, type Instrument, type SessionMode, type Strategy } from '@/shared/api/client'
import { cn } from '@/shared/lib/cn'
import { holesOf } from '@/shared/lib/instruments'
import { DISPLAY_TIME_ZONE_LABEL } from '@/shared/lib/time'
import { Button } from '@/shared/ui/Button'
import { controlClass } from '@/shared/ui/controlClass'
import { Field } from '@/shared/ui/Field'
import { IconButton } from '@/shared/ui/IconButton'
import {
  MONTHLY,
  anchorOptions,
  confirmOptions,
  coverageOf,
  datasetsFor,
  monthlyCoverage,
  monthlyRanges,
  monthsPresent,
  planMonths,
  rangeWarnings,
  singleTimeframe,
  strategyKey,
  strategyOf,
  toRequest,
  validate,
  withAnchor,
  withSource,
  withStrategy,
  withSymbol,
  type FormState,
} from './formModel'
import { DataTimeline } from './DataTimeline'
import { MODE_DESCRIPTION, MODE_LABEL } from './labels'
import { SymbolPicker } from './SymbolPicker'

const MODE_ICON: Record<SessionMode, typeof Hand> = { MANUAL: Hand, AUTO: Workflow }

interface NewBacktestDialogProps {
  onClose: () => void
  datasets: Dataset[]
  strategies: Strategy[]
  instruments: Instrument[]
  /** Whether months can be downloaded here; without it only imported datasets can be used. */
  canDownload: boolean
  /** Starting values: defaults, or the settings of the session being copied. */
  initial: FormState
  /** Name of the session whose settings were copied, if any. */
  copiedFrom?: string
}

/** Mounted only while open, so every opening starts from `initial`. */
export function NewBacktestDialog({ onClose, datasets, strategies, instruments, canDownload, initial, copiedFrom }: NewBacktestDialogProps) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [form, setForm] = useState(initial)
  const [advancedOpen, setAdvancedOpen] = useState(false)
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => setForm((f) => ({ ...f, [key]: value }))

  const instrument = instruments.find((i) => i.symbol === form.symbol)
  const spans = useMemo(() => instrument?.data_spans ?? [], [instrument])
  const allSpans = useMemo(() => instruments.flatMap((i) => i.data_spans), [instruments])
  const symbolDatasets = datasetsFor(datasets, form.symbol)
  const monthly = form.datasetId === MONTHLY
  const dataset = monthly ? undefined : symbolDatasets.find((d) => d.id === form.datasetId)
  const coverage = dataset ? coverageOf(dataset) : monthly ? monthlyCoverage(spans) : null
  const strategy = strategyOf(strategies, form.strategyKey)
  const oneTimeframe = singleTimeframe(strategy)
  const errors = validate(form, dataset, spans, strategy)
  const valid = Object.keys(errors).length === 0
  const warnings = dataset && valid ? rangeWarnings(form, dataset, strategy?.warmup_bars) : []
  const months = monthly && valid ? planMonths(form, spans, strategy?.warmup_bars, strategy?.warmup_hours_at_least) : []
  const ranges = monthlyRanges(spans)
  const holes = holesOf(spans)
  const present = monthsPresent(months, datasets, form.symbol)
  const toFetch = months.length - present.length
  const request = toRequest(form, strategy)
  const requestKey = JSON.stringify(request)
  // One command id per distinct request: resending the same form after a network error
  // cannot create a second session, while an edited form is a new command.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const commandId = useMemo(() => crypto.randomUUID(), [requestKey])

  const create = useMutation({
    mutationFn: () => api.createSession(commandId, request),
    onSuccess: async (session) => {
      await queryClient.invalidateQueries({ queryKey: ['sessions'] })
      void navigate(`/sessions/${session.id}`)
    },
  })

  const stopSettings = (
    <StopSettings form={form} errors={errors} set={set} pipHint={instrument ? `${form.symbol} 預設 ${instrument.default_sl_pips} pips，1 pip = ${instrument.pip_size}` : undefined} />
  )
  const advancedSummary = [
    `初始 $${Number(form.initialBalance || 0).toLocaleString('en-US')}`,
    `風險 ${form.riskPct || '—'}%`,
    `槓桿 1:${form.leverage || '—'}`,
    ...(form.mode === 'MANUAL'
      ? [form.slMode === 'FIXED_PIPS' ? `SL ${form.slPips} pips` : '結構 SL', `TP ${form.tpRr}R`]
      : []),
  ].join(' · ')
  const advancedHasError = Boolean(
    errors.initialBalance || errors.riskPct || errors.leverage || errors.name ||
      (form.mode === 'MANUAL' && (errors.slPips || errors.slBufferPips || errors.tpRr)),
  )

  return (
    <Dialog.Root open onOpenChange={(open) => !open && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/55" />
        <Dialog.Content
          data-testid="new-backtest-dialog"
          // A click beside the form must not throw away what was filled in: the dialog
          // closes with 取消, the close button or Esc.
          onInteractOutside={(event) => event.preventDefault()}
          className="fixed top-1/2 left-1/2 z-50 flex max-h-[calc(100vh-32px)] w-[min(580px,calc(100vw-24px))] -translate-x-1/2 -translate-y-1/2 flex-col rounded-lg border border-border-strong bg-surface shadow-pop"
        >
          <header className="flex shrink-0 items-start justify-between gap-3 px-6 pt-5 pb-4">
            <div>
              <Dialog.Title className="text-[17px] font-semibold text-text">新增回測</Dialog.Title>
              <Dialog.Description className="mt-1 text-[13px] text-muted">
                {copiedFrom ? `已帶入「${copiedFrom}」的設定，可以修改後建立新的回測。` : '用預設值就能開始；設定在建立後固定，要調整請複製成新的回測。'}
              </Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <IconButton label="關閉" className="-mt-1 -mr-2">
                <X size={17} />
              </IconButton>
            </Dialog.Close>
          </header>

          <form
            className="flex min-h-0 flex-1 flex-col"
            noValidate
            onSubmit={(event) => {
              event.preventDefault()
              if (valid && !create.isPending) create.mutate()
            }}
          >
            <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-6 pb-5">
              <div role="radiogroup" aria-label="回測模式" className="grid grid-cols-2 gap-2">
                {(['MANUAL', 'AUTO'] as const).map((mode) => {
                  const Icon = MODE_ICON[mode]
                  const selected = form.mode === mode
                  return (
                    <button
                      key={mode}
                      type="button"
                      role="radio"
                      aria-checked={selected}
                      onClick={() => set('mode', mode)}
                      data-testid={`mode-${mode}`}
                      className={cn(
                        'flex flex-col gap-1 rounded-md border p-3 text-left transition-colors duration-150',
                        selected ? 'border-accent bg-accent-soft' : 'border-border-strong hover:bg-hover',
                      )}
                    >
                      <span className={cn('flex items-center gap-2 text-[13px] font-semibold', selected ? 'text-accent' : 'text-text')}>
                        <Icon size={15} />
                        {MODE_LABEL[mode]}
                      </span>
                      <span className="text-xs leading-relaxed text-muted">{MODE_DESCRIPTION[mode]}</span>
                    </button>
                  )
                })}
              </div>

              <div className="grid grid-cols-2 gap-3">
                <Field label="商品">
                  {(control) => (
                    <SymbolPicker
                      id={control.id}
                      instruments={instruments}
                      value={form.symbol}
                      onChange={(next) => setForm((f) => withSymbol(f, datasets, next))}
                      describe={
                        canDownload
                          ? undefined
                          : (i) => {
                              const count = datasetsFor(datasets, i.symbol).length
                              return count ? { text: `已匯入 ${count} 份資料` } : { text: '這台電腦沒有資料', disabled: true }
                            }
                      }
                    />
                  )}
                </Field>
                <Field label="策略" error={errors.strategyKey}>
                  {(control) => (
                    <select
                      {...control}
                      className={controlClass}
                      value={form.strategyKey}
                      onChange={(e) => {
                        const chosen = strategyOf(strategies, e.target.value)
                        if (chosen) setForm((f) => withStrategy(f, chosen))
                      }}
                      data-testid="form-strategy"
                    >
                      {strategies.map((s) => (
                        <option key={strategyKey(s)} value={strategyKey(s)}>
                          {s.display_name} v{s.version}
                          {s.status === 'PROVISIONAL' ? ' · 未校準' : ''}
                        </option>
                      ))}
                    </select>
                  )}
                </Field>
              </div>

              {symbolDatasets.length > 0 || !monthly ? (
                <Field label="行情資料" hint="Exness 逐月資料：選好日期即可，缺少的月份會在建立後自動下載。">
                  {(control) => (
                    <select
                      {...control}
                      className={controlClass}
                      value={form.datasetId}
                      onChange={(e) => setForm((f) => withSource(f, datasets, e.target.value, spans))}
                      data-testid="form-source"
                    >
                      <option value={MONTHLY}>Exness 逐月資料（依日期自動下載）</option>
                      {symbolDatasets.map((d) => (
                        <option key={d.id} value={d.id}>
                          已匯入：{d.label}
                        </option>
                      ))}
                    </select>
                  )}
                </Field>
              ) : null}

              <div>
                <div className="grid grid-cols-2 gap-3">
                  <Field label="起日" error={errors.startDate}>
                    {(control) => (
                      <input
                        {...control}
                        type="date"
                        className={cn(controlClass, 'tabular')}
                        min={coverage?.first}
                        max={coverage?.last}
                        value={form.startDate}
                        disabled={!coverage}
                        onChange={(e) => set('startDate', e.target.value)}
                        data-testid="form-start"
                      />
                    )}
                  </Field>
                  <Field label="迄日（含當日）" error={errors.endDate}>
                    {(control) => (
                      <input
                        {...control}
                        type="date"
                        className={cn(controlClass, 'tabular')}
                        min={form.startDate || coverage?.first}
                        max={coverage?.last}
                        value={form.endDate}
                        disabled={!coverage}
                        onChange={(e) => set('endDate', e.target.value)}
                        data-testid="form-end"
                      />
                    )}
                  </Field>
                </div>
                <p className={cn('tabular mt-1.5 text-xs', errors.datasetId ? 'text-loss' : 'text-faint')} data-testid="form-coverage">
                  {coverage && dataset
                    ? `可用資料 ${coverage.first} 至 ${coverage.last} · ${dataset.synthetic ? '合成資料' : dataset.provider} · ${DISPLAY_TIME_ZONE_LABEL}`
                    : monthly
                      ? ranges.length
                        ? `${form.symbol} 可回測 ${ranges.map((r) => `${r.first} 至 ${r.last}`).join('、')} · ${DISPLAY_TIME_ZONE_LABEL}`
                        : `${form.symbol} 沒有可以下載的 Exness 資料。`
                      : errors.datasetId}
                </p>
                {monthly && holes.length ? (
                  <p className="tabular mt-1 flex items-center gap-1.5 text-xs text-warning" data-testid="form-data-hole">
                    <TriangleAlert size={13} className="shrink-0" />
                    Exness 沒有 {holes.map((h) => `${h.first} 至 ${h.last}`).join('、')} 的 {form.symbol} 資料，這段期間不能回測。
                  </p>
                ) : null}
                {monthly ? (
                  <DataTimeline
                    symbol={form.symbol}
                    spans={spans}
                    allSpans={allSpans}
                    datasets={datasets}
                    startDate={form.startDate}
                    endDate={form.endDate}
                    invalid={Boolean(errors.startDate || errors.endDate)}
                  />
                ) : null}
              </div>

              <div className="grid grid-cols-2 gap-3">
                <Field label={oneTimeframe ? '時間框架' : '主週期'} hint={oneTimeframe ? '回測的主要週期，開啟圖表時先顯示它。' : '策略判斷市場結構用的週期。'}>
                  {(control) => (
                    <select
                      {...control}
                      className={cn(controlClass, 'tabular')}
                      value={form.anchor}
                      onChange={(e) => setForm((f) => withAnchor(f, e.target.value as Timeframe))}
                      data-testid="form-anchor"
                    >
                      {anchorOptions(strategy).map((tf) => (
                        <option key={tf}>{tf}</option>
                      ))}
                    </select>
                  )}
                </Field>
                {oneTimeframe ? null : (
                  <Field label="次週期" hint="確認 CHoCH 用，必須小於主週期。" error={errors.confirm}>
                    {(control) => (
                      <select
                        {...control}
                        className={cn(controlClass, 'tabular')}
                        value={form.confirm}
                        onChange={(e) => set('confirm', e.target.value as Timeframe)}
                        data-testid="form-confirm"
                      >
                        {confirmOptions(form.anchor).map((tf) => (
                          <option key={tf}>{tf}</option>
                        ))}
                      </select>
                    )}
                  </Field>
                )}
                {(strategy?.options ?? []).map((option) => (
                  <Field key={option.name} label={option.label} hint={option.note}>
                    {(control) => (
                      <select
                        {...control}
                        className={controlClass}
                        value={form.strategyParams[option.name] ?? option.default}
                        onChange={(e) => set('strategyParams', { ...form.strategyParams, [option.name]: e.target.value })}
                        data-testid={`form-option-${option.name}`}
                      >
                        {option.choices.map((choice) => (
                          <option key={choice.value} value={choice.value}>
                            {choice.label}
                          </option>
                        ))}
                      </select>
                    )}
                  </Field>
                ))}
              </div>

              {form.mode === 'AUTO' ? (
                <section aria-label="自動成交規則" className="flex flex-col gap-3 rounded-md border border-border p-3">
                  <p className="text-xs text-muted">
                    每個策略訊號以下一筆可成交報價市價進場，停損與停利依下列規則。這些是可修改的候選設定，不是策略建議。
                  </p>
                  {stopSettings}
                </section>
              ) : null}

              <section className="rounded-md border border-border">
                <button
                  type="button"
                  aria-expanded={advancedOpen}
                  onClick={() => setAdvancedOpen((open) => !open)}
                  data-testid="form-advanced"
                  className="flex w-full items-center gap-2 rounded-md px-3 py-2.5 text-left hover:bg-hover"
                >
                  <ChevronRight size={15} className={cn('shrink-0 text-muted transition-transform duration-150', advancedOpen && 'rotate-90')} />
                  <span className="text-[13px] font-medium text-text">進階設定</span>
                  <span className={cn('tabular ml-auto truncate text-xs', advancedHasError ? 'text-loss' : 'text-faint')}>
                    {advancedHasError ? '有欄位需要修正' : advancedSummary}
                  </span>
                </button>
                {advancedOpen || advancedHasError ? (
                  <div className="flex flex-col gap-3 border-t border-border p-3">
                    <div className="grid grid-cols-3 gap-3">
                      <NumberField label="初始資金（USD）" value={form.initialBalance} error={errors.initialBalance} onChange={(v) => set('initialBalance', v)} testId="form-balance" />
                      <NumberField label="每筆風險（%）" value={form.riskPct} error={errors.riskPct} onChange={(v) => set('riskPct', v)} testId="form-risk" />
                      <NumberField label="槓桿（1:N）" value={form.leverage} error={errors.leverage} onChange={(v) => set('leverage', v)} testId="form-leverage" />
                    </div>
                    <p className="text-xs text-faint">每筆風險以下單當時的已實現餘額計算。</p>
                    {form.mode === 'MANUAL' ? (
                      <>
                        <div className="h-px bg-border" />
                        <p className="text-xs text-muted">
                          研究用成交規則：只用來替每個策略訊號計算 RR 統計，不會改變你人工下的單，也不影響帳戶資金。
                        </p>
                        {stopSettings}
                      </>
                    ) : null}
                    <div className="h-px bg-border" />
                    <Field label="名稱（選填）" hint="留空會依商品、模式與日期自動命名。" error={errors.name}>
                      {(control) => (
                        <input {...control} className={controlClass} value={form.name} maxLength={80} onChange={(e) => set('name', e.target.value)} data-testid="form-name" />
                      )}
                    </Field>
                  </div>
                ) : null}
              </section>

              {months.length ? (
                <Note tone="info" testId="form-months">
                  會使用 {months[0]}
                  {months.length > 1 ? ` 至 ${months.at(-1)}` : ''} 共 {months.length} 個月的資料（含起日前的暖機）。
                  {toFetch === 0
                    ? '都已經在這台電腦上，建立後就能開始。'
                    : `${present.length ? `已有 ${present.length} 個月，` : ''}需要下載 ${toFetch} 個月，建立後在背景下載${form.mode === 'AUTO' ? '，下載完成前自動回測會先排隊' : '，完成後就能開始播放'}。`}
                </Note>
              ) : null}
              {warnings.map((warning) => (
                <Note key={warning.code} tone="warning" testId={`form-warning-${warning.code}`}>
                  {warning.message}
                </Note>
              ))}
              <Note tone="info">
                這是歷史行情模擬，不會送出任何真實交易。
                {strategy?.status === 'PROVISIONAL' ? '所選策略為未校準的暫定版本，結果只供研究。' : ''}
              </Note>
              {strategy && !strategy.gives_signals ? (
                <Note tone="info" testId="form-no-signals">
                  {strategy.display_name} v{strategy.version} 只在圖上標出結構，不產生訊號。
                  {form.mode === 'AUTO' ? '自動回測會跑完整段期間並標出結果，但不會有任何交易。' : ''}
                </Note>
              ) : null}
              {create.isError ? (
                <Note tone="error" testId="form-submit-error">
                  建立失敗：{create.error.message}　你的設定都還在，可以直接再試一次。
                </Note>
              ) : null}
            </div>

            <footer className="flex shrink-0 justify-end gap-2 border-t border-border px-6 py-4">
              <Button onClick={onClose}>取消</Button>
              <Button type="submit" variant="primary" disabled={!valid || create.isPending} data-testid="form-submit">
                {create.isPending ? '建立中…' : form.mode === 'AUTO' ? '建立回測' : '開始回測'}
              </Button>
            </footer>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

interface StopSettingsProps {
  form: FormState
  errors: ReturnType<typeof validate>
  set: <K extends keyof FormState>(key: K, value: FormState[K]) => void
  pipHint?: string
}

function StopSettings({ form, errors, set, pipHint }: StopSettingsProps) {
  return (
    <div className="grid grid-cols-3 gap-3">
      <Field label="停損方式">
        {(control) => (
          <select
            {...control}
            className={controlClass}
            value={form.slMode}
            onChange={(e) => set('slMode', e.target.value as FormState['slMode'])}
            data-testid="form-sl-mode"
          >
            <option value="FIXED_PIPS">固定 pips</option>
            <option value="STRUCTURE">結構高低點</option>
          </select>
        )}
      </Field>
      {form.slMode === 'FIXED_PIPS' ? (
        <NumberField label="SL 距離（pips）" hint={pipHint} value={form.slPips} error={errors.slPips} onChange={(v) => set('slPips', v)} testId="form-sl-pips" />
      ) : (
        <NumberField label="SL 緩衝（pips）" hint="加在結構點之外，可為 0。" value={form.slBufferPips} error={errors.slBufferPips} onChange={(v) => set('slBufferPips', v)} testId="form-sl-buffer" />
      )}
      <NumberField label="TP（R 倍數）" hint="2 代表 1:2。" value={form.tpRr} error={errors.tpRr} onChange={(v) => set('tpRr', v)} testId="form-tp-rr" />
    </div>
  )
}

interface NumberFieldProps {
  label: string
  value: string
  onChange: (value: string) => void
  error?: string
  hint?: string
  testId?: string
}

/** Numbers are kept as text and sent as decimal strings, so nothing is rounded on the way. */
function NumberField({ label, value, onChange, error, hint, testId }: NumberFieldProps) {
  return (
    <Field label={label} error={error} hint={hint}>
      {(control) => (
        <input
          {...control}
          inputMode="decimal"
          autoComplete="off"
          className={cn(controlClass, 'tabular')}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          data-testid={testId}
        />
      )}
    </Field>
  )
}

const NOTE_TONE = {
  info: { className: 'border-border text-muted', icon: Info },
  warning: { className: 'border-warning/40 bg-warning-soft text-warning', icon: TriangleAlert },
  error: { className: 'border-loss/50 bg-loss/10 text-loss', icon: TriangleAlert },
} as const

function Note({ tone, children, testId }: { tone: keyof typeof NOTE_TONE; children: ReactNode; testId?: string }) {
  const { className, icon: Icon } = NOTE_TONE[tone]
  return (
    <p role={tone === 'error' ? 'alert' : undefined} data-testid={testId} className={cn('flex gap-2 rounded-md border px-3 py-2 text-xs leading-relaxed', className)}>
      <Icon size={14} className="mt-0.5 shrink-0" />
      <span>{children}</span>
    </p>
  )
}
