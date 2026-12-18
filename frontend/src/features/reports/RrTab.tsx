import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import { useMemo, useState } from 'react'
import { formatSigned, pnlClass } from '@/features/trading/format'
import { SIDE_LABEL } from '@/features/trading/labels'
import { api, type Report, type RrCohort, type RrParams, type RrSample, type RrStudy, type RrTarget } from '@/shared/api/client'
import { cn } from '@/shared/lib/cn'
import { formatDateTime } from '@/shared/lib/time'
import { Button } from '@/shared/ui/Button'
import { controlClass } from '@/shared/ui/controlClass'
import { Segmented } from '@/shared/ui/Segmented'
import { Tooltip } from '@/shared/ui/Tooltip'
import { Card, Empty, Kpi, Pager, SortHeader, td, th } from './parts'
import { DEFAULT_RR, nextSort, pageCount, pageOf, rLabel, rrParamsError, sortRows, type Sort } from './reportView'

const PAGE_SIZE = 25

const EXCLUDED_REASON: Record<string, string> = {
  NO_FILL_TICK: '訊號之後到期末沒有可成交的報價',
  NO_VALID_SL: '沒有有效的停損',
  INVALID_INITIAL_RISK: '成交價已越過停損，初始風險無效',
}

const COHORT_TEXT: Record<RrCohort, string> = {
  SIGNALS:
    '每一個策略訊號都當成一筆獨立的假想進場：在訊號後的下一筆報價以市價成交，停損依這個回測保存的規則。它不動用資金，所以不會因為保證金不足或已有持倉而消失。',
  TRADES: '帳戶裡實際成交的每一筆交易，用真實的進場價與原始停損。期末還沒平倉的交易也算樣本；沒有成交的委託沒有進場價，不算樣本。',
}

type SampleSortKey = 'entry_ts_ms' | 'realized_r' | 'max_r_before_stop' | 'max_r_until_end'

interface RrTabProps {
  report: Report
  onLocate?: (utcMs: number) => void
  /** The grid cannot be changed where the study is a stored copy (the cloud service). */
  fixedGrid?: boolean
}

export function RrTab({ report, onLocate, fixedGrid = false }: RrTabProps) {
  const sessionId = report.session.id
  const [cohort, setCohort] = useState<RrCohort>('SIGNALS')
  const [applied, setApplied] = useState(DEFAULT_RR)
  const [draft, setDraft] = useState(DEFAULT_RR)
  const params: RrParams = fixedGrid ? { cohort } : { cohort, ...applied }
  const study = useQuery({
    queryKey: ['rr', sessionId, report.session.revision, params],
    queryFn: () => api.rr(sessionId, params),
    placeholderData: keepPreviousData,
    staleTime: Infinity,
  })
  const draftError = rrParamsError(draft)
  const dirty = JSON.stringify(draft) !== JSON.stringify(applied)
  const field = (key: keyof typeof draft, label: string, suffix: string) => (
    <label className="flex items-center gap-1.5 text-xs whitespace-nowrap text-muted">
      {label}
      <span className="relative">
        <input
          inputMode="decimal"
          value={draft[key]}
          onChange={(e) => setDraft((d) => ({ ...d, [key]: e.target.value }))}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !draftError) setApplied(draft)
          }}
          aria-invalid={Boolean(draftError)}
          data-testid={`rr-${key}`}
          className={cn(controlClass, 'tabular h-8 w-[68px] pr-6 text-right text-xs')}
        />
        <span className="pointer-events-none absolute top-1/2 right-2 -translate-y-1/2 text-[11px] text-faint">{suffix}</span>
      </span>
    </label>
  )

  return (
    <div className="flex flex-col gap-4">
      <Card>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
          <Segmented
            label="分析的母體"
            size="md"
            value={cohort}
            onChange={setCohort}
            options={[
              { value: 'SIGNALS', label: '策略訊號', testId: 'rr-cohort-signals' },
              { value: 'TRADES', label: '實際成交', testId: 'rr-cohort-trades' },
            ]}
          />
          <div className={cn('flex flex-wrap items-center gap-3', fixedGrid && 'hidden')}>
            {field('low', '目標從', 'R')}
            {field('high', '到', 'R')}
            {field('step', '每', 'R')}
            {field('threshold', '觸及率門檻', '%')}
            <Button size="sm" variant={dirty ? 'primary' : 'secondary'} disabled={!dirty || Boolean(draftError)} onClick={() => setApplied(draft)} data-testid="rr-apply">
              套用
            </Button>
          </div>
          <a
            href={api.rrCsvUrl(sessionId, params)}
            download
            data-testid="rr-csv"
            className="ml-auto inline-flex h-8 items-center gap-1.5 rounded-md border border-border-strong px-2.5 text-xs text-text hover:bg-hover"
          >
            <Download size={14} />
            匯出 RR 分析 CSV
          </a>
        </div>
        {draftError ? (
          <p className="border-t border-border px-4 py-2 text-xs text-loss" role="alert" data-testid="rr-params-error">
            {draftError}
          </p>
        ) : null}
        <p className="border-t border-border px-4 py-2 text-xs leading-relaxed text-muted" data-testid="rr-cohort-text">
          {COHORT_TEXT[cohort]}
          {fixedGrid && study.data ? (
            <span className="tabular mt-1 block text-faint" data-testid="rr-fixed-grid">
              級距是上傳時的設定：{Number(study.data.low)}R 到 {Number(study.data.high)}R，每 {Number(study.data.step)}R，觸及率門檻 {Number(study.data.threshold_pct)}%。要用其他級距分析，請在桌面版操作。
            </span>
          ) : null}
        </p>
      </Card>

      {study.isError ? (
        <Card>
          <Empty testId="rr-error">
            無法計算 RR 分析：{study.error.message}
            <Button size="sm" className="ml-3" onClick={() => void study.refetch()}>
              重試
            </Button>
          </Empty>
        </Card>
      ) : !study.data ? (
        <Card>
          <Empty testId="rr-loading">正在逐筆報價計算…</Empty>
        </Card>
      ) : (
        <StudyView study={study.data} stale={study.isPlaceholderData} onLocate={onLocate} />
      )}
    </div>
  )
}

function StudyView({ study, stale, onLocate }: { study: RrStudy; stale: boolean; onLocate?: (utcMs: number) => void }) {
  const reasons = Object.entries(study.excluded_reasons)
  const meeting = study.largest_target_meeting_threshold
  return (
    <div className={cn('flex flex-col gap-4 transition-opacity duration-150', stale && 'opacity-60')} aria-busy={stale} data-testid="rr-study" data-cohort={study.cohort}>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Kpi
          label="有效樣本"
          value={study.valid}
          detail={`母體 ${study.total} 筆 · 排除 ${study.excluded_count} 筆`}
          testId="rr-kpi-valid"
        />
        <Kpi
          label={`觸及率達 ${Number(study.threshold_pct)}% 的最大 RR`}
          value={meeting === null ? 'N/A' : rLabel(meeting)}
          detail={meeting === null ? (study.valid ? '這組級距裡沒有目標達到門檻' : '沒有有效樣本') : `分母為全部 ${study.valid} 筆有效樣本`}
          testId="rr-kpi-threshold"
        />
        <Kpi
          label="已完成樣本平均 R 最高的目標"
          value={study.best_mean_target === null ? 'N/A' : rLabel(study.best_mean_target)}
          detail={study.best_mean_r === null ? '沒有已完成的樣本' : `平均 ${formatSigned(study.best_mean_r, 'R')}，僅描述這段歷史`}
          tone={study.best_mean_target === null ? undefined : 'text-text'}
          testId="rr-kpi-best"
        />
        <Kpi
          label="觀察期間"
          value={<span className="text-[15px]">{formatDateTime(study.observed_until_utc_ms)}</span>}
          detail={study.provisional ? '回測進行中：只看到回放位置為止' : '觀察到回測期間結束'}
          testId="rr-kpi-until"
        />
      </div>

      {study.provisional ? (
        <p className="rounded-md border border-warning/40 bg-warning-soft px-3 py-2 text-xs text-warning" data-testid="rr-provisional">
          回測還在進行中。以下是截至回放位置的暫時結果，不包含之後的任何行情，繼續回放後會改變。
        </p>
      ) : null}

      {study.valid === 0 ? (
        <Card>
          <Empty testId="rr-empty">
            {study.cohort === 'SIGNALS' ? '到目前為止沒有可分析的策略訊號。' : '這個回測沒有可分析的成交。'}
            {study.excluded_count ? `（${study.excluded_count} 筆被排除，原因列在下方）` : ''}
          </Empty>
        </Card>
      ) : (
        <>
          <TargetChart study={study} />
          <SamplesTable study={study} onLocate={onLocate} />
        </>
      )}

      {reasons.length || study.unfilled_orders ? (
        <Card title="沒有納入的項目">
          <ul className="px-4 py-3 text-xs leading-relaxed text-muted" data-testid="rr-excluded">
            {reasons.map(([reason, count]) => (
              <li key={reason}>
                {count} 筆：{EXCLUDED_REASON[reason] ?? reason}
              </li>
            ))}
            {study.unfilled_orders ? <li>{study.unfilled_orders} 張委託沒有成交（取消、被拒或到期），沒有進場價，所以不是樣本。</li> : null}
          </ul>
        </Card>
      ) : null}
    </div>
  )
}

const SEGMENTS = [
  { key: 'hit', label: '先達目標', className: 'bg-profit' },
  { key: 'stopped', label: '先到停損', className: 'bg-loss' },
  { key: 'unresolved', label: '未完成', className: 'bg-border-strong' },
] as const

/** One row per target: how the same samples split three ways, and the mean result of the
 *  counterfactual trades that finished. */
function TargetChart({ study }: { study: RrStudy }) {
  const n = study.valid
  const threshold = Number(study.threshold_pct)
  const meeting = study.largest_target_meeting_threshold
  const scale = Math.max(0.01, ...study.targets.map((t) => Math.abs(Number(t.mean_alternative_r ?? 0))))
  return (
    <Card
      title="各目標的結果"
      aside={
        <ul className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted" aria-label="圖例">
          {SEGMENTS.map((segment) => (
            <li key={segment.key} className="flex items-center gap-1.5">
              <span className={cn('size-2.5 rounded-[2px]', segment.className)} />
              {segment.label}
            </li>
          ))}
          <li className="flex items-center gap-1.5">
            <span className="h-3 w-0 border-l border-dashed border-text" />
            門檻 {threshold}%
          </li>
        </ul>
      }
    >
      <div className="overflow-x-auto">
        <table className="w-full min-w-[860px] border-collapse text-[13px]" data-testid="rr-targets">
          <thead>
            <tr className="border-b border-border">
              <th className={cn(th, 'w-16')}>目標</th>
              <th className={th}>同一批 {n} 筆樣本的結果</th>
              <th className={cn(th, 'w-20 text-right')}>觸及率</th>
              <th className={cn(th, 'w-28 text-right')}>達標／停損／未完成</th>
              <th className={cn(th, 'w-[220px] border-l border-border pl-4')}>已完成樣本的平均 R</th>
              <th className={cn(th, 'w-24 text-right')}>已完成</th>
            </tr>
          </thead>
          <tbody className="tabular">
            {study.targets.map((target) => (
              <TargetRow key={target.target} target={target} n={n} threshold={threshold} scale={scale} highlighted={target.target === meeting} />
            ))}
          </tbody>
        </table>
      </div>
      <p className="border-t border-border px-4 py-2 text-[11px] leading-relaxed text-faint">
        觸及率的分母是全部有效樣本，未完成不算停損也不算達標。平均 R 只計已經分出結果的樣本（達標時以當下可成交價計，跳空可能高於目標；停損可能低於 −1R），
        目標越遠未完成越多，數字會偏向樂觀或悲觀，請連同「已完成」一起看。這是每筆獨立的假設結果，不等於改用該停利後的帳戶淨利；
        樣本可能在時間上重疊，也不代表未來的機率。
      </p>
    </Card>
  )
}

interface TargetRowProps {
  target: RrTarget
  n: number
  threshold: number
  scale: number
  highlighted: boolean
}

function TargetRow({ target, n, threshold, scale, highlighted }: TargetRowProps) {
  const mean = target.mean_alternative_r === null ? null : Number(target.mean_alternative_r)
  const width = mean === null ? 0 : (Math.abs(mean) / scale) * 50
  const detail = (
    <span className="tabular block leading-relaxed">
      <b className="font-semibold">目標 {rLabel(target.target)}</b>
      <br />
      先達目標 {target.hit} 筆（{target.hit_rate_pct}%）
      <br />
      先到停損 {target.stopped} 筆（{target.stop_rate_pct}%）
      <br />
      未完成 {target.unresolved} 筆（{target.unresolved_rate_pct}%）
      <br />
      只看已完成 {target.resolved} 筆：達標 {target.resolved_hit_rate_pct ?? 'N/A'}
      {target.resolved_hit_rate_pct === null ? '' : '%'}
    </span>
  )
  return (
    <tr
      className={cn('border-b border-border/60 last:border-b-0', highlighted && 'bg-accent-soft')}
      data-testid="rr-target-row"
      data-target={target.target}
      data-highlighted={highlighted}
    >
      <td className={cn(td, 'font-medium text-text')}>
        {rLabel(target.target)}
        {highlighted ? <span className="sr-only">（達門檻的最大目標）</span> : null}
      </td>
      <td className="px-3 py-1.5">
        <Tooltip label={detail} side="top">
          <div className="relative flex h-5 w-full gap-[2px]" tabIndex={0} aria-label={`目標 ${rLabel(target.target)}：達標 ${target.hit}、停損 ${target.stopped}、未完成 ${target.unresolved}`}>
            {SEGMENTS.map((segment) => {
              const count = target[segment.key]
              if (!count) return null
              const share = (count / n) * 100
              return (
                <span
                  key={segment.key}
                  className={cn('flex h-full min-w-[3px] items-center justify-center overflow-hidden rounded-[3px] text-[11px] font-medium', segment.className, segment.key === 'unresolved' ? 'text-text' : 'text-bg')}
                  style={{ flexGrow: count, flexBasis: 0 }}
                  data-segment={segment.key}
                >
                  {share >= 9 ? count : null}
                </span>
              )
            })}
            <span className="pointer-events-none absolute inset-y-[-3px] w-0 border-l border-dashed border-text" style={{ left: `${threshold}%` }} />
          </div>
        </Tooltip>
      </td>
      <td className={cn(td, 'text-right font-medium text-text')} data-testid="rr-hit-rate">
        {target.hit_rate_pct === null ? 'N/A' : `${target.hit_rate_pct}%`}
      </td>
      <td className={cn(td, 'text-right text-muted')}>
        {target.hit}／{target.stopped}／{target.unresolved}
      </td>
      <td className="border-l border-border py-1.5 pr-3 pl-4">
        <div className="flex items-center gap-2">
          <div className="relative h-3 flex-1" aria-hidden>
            <span className="absolute inset-y-[-2px] left-1/2 w-px bg-border-strong" />
            {mean !== null && width > 0 ? (
              <span
                className={cn('absolute inset-y-0 rounded-[2px]', mean >= 0 ? 'left-1/2 bg-profit' : 'right-1/2 bg-loss')}
                style={{ width: `${width}%` }}
              />
            ) : null}
          </div>
          <span className={cn('w-14 shrink-0 text-right', mean === null ? 'text-faint' : pnlClass(target.mean_alternative_r))} data-testid="rr-mean-r">
            {mean === null ? 'N/A' : formatSigned(target.mean_alternative_r, 'R')}
          </span>
        </div>
      </td>
      <td className={cn(td, 'text-right text-muted')}>
        {target.resolved}／{n}
      </td>
    </tr>
  )
}

function SamplesTable({ study, onLocate }: { study: RrStudy; onLocate?: (utcMs: number) => void }) {
  const [sort, setSort] = useState<Sort<SampleSortKey>>({ key: 'entry_ts_ms', descending: false })
  const [page, setPage] = useState(0)
  const rows = useMemo(() => sortRows<RrSample, SampleSortKey>(study.samples, sort), [study.samples, sort])
  const pages = pageCount(rows.length, PAGE_SIZE)
  const current = Math.min(page, pages - 1)
  const onSort = (key: SampleSortKey) => {
    setSort((s) => nextSort(s, key))
    setPage(0)
  }
  const r = (value: string | null) => (value === null ? '—' : formatSigned(value, 'R'))
  return (
    <Card title="樣本明細" aside={onLocate ? <span className="text-xs text-faint">點一列可在圖表上查看進場位置</span> : undefined}>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[13px]" data-testid="rr-samples">
          <thead>
            <tr className="border-b border-border">
              <SortHeader label="進場時間" sortKey="entry_ts_ms" sort={sort} onSort={onSort} align="left" />
              <th className={th}>方向</th>
              <th className={cn(th, 'text-right')}>進場</th>
              <th className={cn(th, 'text-right')}>原始停損</th>
              <th className={cn(th, 'text-right')}>風險 pips</th>
              <SortHeader label="實際 R" sortKey="realized_r" sort={sort} onSort={onSort} />
              <SortHeader label="停損前最大 R" sortKey="max_r_before_stop" sort={sort} onSort={onSort} />
              <SortHeader label="期末前最大 R" sortKey="max_r_until_end" sort={sort} onSort={onSort} />
              <th className={th}>原始停損</th>
              <th className={th}>對應交易</th>
            </tr>
          </thead>
          <tbody className="tabular">
            {pageOf(rows, current, PAGE_SIZE).map((sample) => (
              <tr
                key={sample.key}
                onClick={onLocate ? () => onLocate(sample.entry_ts_ms) : undefined}
                data-testid="rr-sample-row"
                className={cn('border-b border-border/60 last:border-b-0', onLocate && 'cursor-pointer hover:bg-hover')}
              >
                <td className={td}>{formatDateTime(sample.entry_ts_ms)}</td>
                <td className={cn(td, 'font-sans font-medium', sample.side === 'BUY' ? 'text-profit' : 'text-loss')}>{SIDE_LABEL[sample.side]}</td>
                <td className={cn(td, 'text-right')}>{sample.entry_price}</td>
                <td className={cn(td, 'text-right text-muted')}>{sample.sl_price}</td>
                <td className={cn(td, 'text-right text-muted')}>{sample.risk_pips}</td>
                <td className={cn(td, 'text-right', pnlClass(sample.realized_r))} title={sample.realized_r === null ? '沒有已完成的實際交易' : undefined}>
                  {r(sample.realized_r)}
                </td>
                <td className={cn(td, 'text-right font-medium text-text')}>{r(sample.max_r_before_stop)}</td>
                <td className={cn(td, 'text-right text-muted')} title="包含碰到原始停損之後的行情，只描述市場，不用來計算觸及率">
                  {r(sample.max_r_until_end)}
                </td>
                <td className={cn(td, 'font-sans', sample.status === 'STOPPED' ? 'text-muted' : 'text-text')}>
                  {sample.stopped_ts_ms ? `${formatDateTime(sample.stopped_ts_ms)} 觸及` : '期間內未觸及'}
                </td>
                <td className={cn(td, 'text-muted')}>{sample.trade_id === null ? '—' : `#${sample.trade_id}`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pager page={current} pages={pages} total={rows.length} onPage={setPage} />
    </Card>
  )
}
