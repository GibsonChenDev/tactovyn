import { useQuery } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { UpdatePanel } from '@/features/update/UpdatePanel'
import { useWorkspace } from '@/features/workspace/workspaceStore'
import { api } from '@/shared/api/client'
import { DISPLAY_TIME_ZONE, formatDate } from '@/shared/lib/time'
import { useTheme } from '@/shared/theme/theme'
import { CandleSchemeSwitch } from '@/shared/ui/CandleSchemeSwitch'
import { Segmented } from '@/shared/ui/Segmented'
import { CloudLinkPanel } from './CloudLinkPanel'
import { DataDownloadPanel } from './DataDownloadPanel'
import { summarizeDatasets } from './datasetSummary'

export function SettingsPage() {
  const theme = useTheme((s) => s.theme)
  const toggleTheme = useTheme((s) => s.toggle)
  const candleScheme = useWorkspace((s) => s.candleScheme)
  const setCandleScheme = useWorkspace((s) => s.setCandleScheme)
  const datasets = useQuery({ queryKey: ['datasets'], queryFn: api.datasets })
  const instruments = useQuery({ queryKey: ['instruments'], queryFn: api.instruments })

  return (
    <div className="mx-auto flex w-full max-w-[960px] flex-1 flex-col px-6 py-6 lg:px-8">
      <header>
        <h1 className="text-[22px] font-semibold tracking-[-0.01em] text-text">設定</h1>
      </header>

      <Group title="顯示">
        <Row label="主題">
          <Segmented
            label="主題"
            size="md"
            value={theme}
            onChange={(next) => next !== theme && toggleTheme()}
            options={[
              { value: 'dark', label: '深色', testId: 'theme-dark' },
              { value: 'light', label: '淺色', testId: 'theme-light' },
            ]}
          />
        </Row>
        <Row label="K 線配色" hint="紅綠：上漲青綠、下跌紅。黑白：上漲空心、下跌實心。">
          <CandleSchemeSwitch size="md" value={candleScheme} onChange={setCandleScheme} />
        </Row>
        <Row label="時區" hint="畫面上的時間與回測起迄日都以這個時區顯示；資料本身以 UTC 儲存。">
          <span className="tabular text-[13px] text-text">{DISPLAY_TIME_ZONE}（UTC+8）</span>
        </Row>
      </Group>

      <Group title="行情資料" description="從 Exness 官方的歷史報價檔下載到這台電腦，只供自己研究使用。匯入後不會被修改；期間以台北時間顯示。">
        <DataDownloadPanel />
        {datasets.isPending ? (
          <Empty>載入中…</Empty>
        ) : datasets.isError ? (
          <Empty>無法載入：{datasets.error.message}</Empty>
        ) : datasets.data.length === 0 ? (
          <Empty>還沒有行情資料。</Empty>
        ) : (
          <Table head={['商品', '涵蓋期間', '報價筆數', '非預期缺口', '來源']} testId="datasets-table">
            {summarizeDatasets(datasets.data).map((d) => (
              <tr key={d.key} className="border-b border-border align-top last:border-b-0">
                <Cell className="font-medium text-text">{d.symbol}</Cell>
                <Cell className="tabular">
                  {d.ranges.map((range) => (
                    <span key={range.firstUtcMs} className="block whitespace-nowrap">
                      {formatDate(range.firstUtcMs)} – {formatDate(range.lastUtcMs)}
                    </span>
                  ))}
                  {d.parts > 1 ? <span className="block text-xs text-faint">共 {d.parts} 個月份檔</span> : null}
                </Cell>
                <Cell className="tabular">{d.tickCount.toLocaleString('en-US')}</Cell>
                <Cell className={d.unexpectedGaps ? 'tabular text-warning' : 'tabular'}>{d.unexpectedGaps}</Cell>
                <Cell className="whitespace-nowrap">{d.synthetic ? '合成資料（非真實行情）' : d.provider}</Cell>
              </tr>
            ))}
          </Table>
        )}
      </Group>

      <Group
        title="商品規格"
        description="採用公開的一般規格，尚未與實際交易帳戶的 MT5 規格核對；手數與損益計算以此為準。"
      >
        {instruments.isPending ? (
          <Empty>載入中…</Empty>
        ) : instruments.isError ? (
          <Empty>無法載入：{instruments.error.message}</Empty>
        ) : (
          <Table head={['商品', '合約大小', '1 pip', '最小跳動', '小數位', '手數（最小／級距／最大）', '規格版本']} testId="instruments-table">
            {instruments.data.map((i) => (
              <tr key={i.symbol} className="border-b border-border last:border-b-0">
                <Cell className="font-medium text-text">{i.symbol}</Cell>
                <Cell className="tabular">{Number(i.contract_size).toLocaleString('en-US')}</Cell>
                <Cell className="tabular">{i.pip_size}</Cell>
                <Cell className="tabular">{i.tick_size}</Cell>
                <Cell className="tabular">{i.price_digits}</Cell>
                <Cell className="tabular">
                  {i.volume_min}／{i.volume_step}／{i.volume_max}
                </Cell>
                <Cell className="whitespace-nowrap">
                  {i.spec_version}
                  {i.verified ? '' : '（未核對）'}
                </Cell>
              </tr>
            ))}
          </Table>
        )}
      </Group>

      <Group
        title="雲端後台"
        description="回測都在這台電腦上進行，不需要登入。連結雲端後台後，可以把回測與交易報表上傳，讓有帳號的人在瀏覽器檢視；沒有上傳的回測不會離開這台電腦。"
      >
        <CloudLinkPanel />
      </Group>

      <Group title="版本與更新" description="啟動時會自動檢查新版本並在背景下載，下載好之後重新啟動就會換成新版。更新只替換程式本身，行情資料與所有回測紀錄都不會變動。">
        <UpdatePanel />
      </Group>
    </div>
  )
}

export function Group({ title, description, children }: { title: string; description?: string; children: ReactNode }) {
  return (
    <section className="mt-6">
      <h2 className="text-[15px] font-semibold text-text">{title}</h2>
      {description ? <p className="mt-1 text-xs text-muted">{description}</p> : null}
      <div className="mt-3 rounded-lg border border-border bg-surface">{children}</div>
    </section>
  )
}

export function Row({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-6 border-b border-border px-4 py-3 last:border-b-0">
      <div className="min-w-0">
        <p className="text-[13px] text-text">{label}</p>
        {hint ? <p className="mt-0.5 text-xs text-faint">{hint}</p> : null}
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  )
}

function Table({ head, children, testId }: { head: string[]; children: ReactNode; testId: string }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] border-collapse text-[13px]" data-testid={testId}>
        <thead>
          <tr className="border-b border-border text-left text-xs text-muted">
            {head.map((title) => (
              <th key={title} className="px-4 py-2.5 font-medium whitespace-nowrap">
                {title}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  )
}

function Cell({ children, className, title }: { children: ReactNode; className?: string; title?: string }) {
  return (
    <td title={title} className={`px-4 py-2.5 text-muted ${className ?? ''}`}>
      {children}
    </td>
  )
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="px-4 py-6 text-center text-[13px] text-muted">{children}</p>
}
