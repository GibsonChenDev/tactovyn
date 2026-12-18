import { useQuery } from '@tanstack/react-query'
import { TriangleAlert } from 'lucide-react'
import { api, type Strategy } from '@/shared/api/client'
import { ProvisionalBadge } from '@/shared/ui/Badges'
import { Button } from '@/shared/ui/Button'
import { PageState } from '@/shared/ui/PageState'

export function StrategyPage() {
  const strategies = useQuery({ queryKey: ['strategies'], queryFn: api.strategies })
  return (
    <div className="mx-auto flex w-full max-w-[960px] flex-1 flex-col px-6 py-6 lg:px-8">
      <header>
        <h1 className="text-[22px] font-semibold tracking-[-0.01em] text-text">策略</h1>
        <p className="mt-1 text-[13px] text-muted">
          每個回測固定使用一個策略版本。規則有修改時會發布新版本，舊回測仍可用原版本重現。
        </p>
      </header>
      {strategies.isError ? (
        <PageState
          title="無法載入策略"
          body={strategies.error.message}
          action={<Button onClick={() => void strategies.refetch()}>重試</Button>}
        />
      ) : strategies.isPending ? (
        <PageState title="載入中…" />
      ) : (
        <div className="mt-5 flex flex-col gap-6">
          {strategies.data.map((strategy) => (
            <StrategyCard key={`${strategy.id}@${strategy.version}`} strategy={strategy} />
          ))}
        </div>
      )}
    </div>
  )
}

function StrategyCard({ strategy }: { strategy: Strategy }) {
  const provisional = strategy.status === 'PROVISIONAL'
  return (
    <article className="rounded-lg border border-border bg-surface" data-testid="strategy-card">
      <header className="flex flex-wrap items-center gap-2 border-b border-border px-5 py-4">
        <h2 className="text-[17px] font-semibold text-text">{strategy.display_name}</h2>
        <span className="tabular rounded-sm bg-elevated px-1.5 py-0.5 text-xs text-muted">v{strategy.version}</span>
        {provisional ? <ProvisionalBadge /> : null}
        <span className="tabular ml-auto text-xs text-faint">{strategy.id}</span>
      </header>

      <div className="flex flex-col gap-5 px-5 py-5">
        {provisional ? (
          <p className="flex gap-2 rounded-md border border-warning/40 bg-warning-soft px-3 py-2.5 text-[13px] leading-relaxed text-warning">
            <TriangleAlert size={15} className="mt-0.5 shrink-0" />
            <span>
              這是依下方原文訂出的暫定候選規則，尚未經過校準。高低點的定義、突破順序、交易方向與失效條件都是工程假設，
              請用具體圖例確認後再升為正式版本。在那之前，所有結果只供研究，不是已驗證的績效或交易建議。
            </span>
          </p>
        ) : null}
        {!strategy.engine_ready ? (
          <p className="rounded-md border border-border px-3 py-2.5 text-[13px] text-muted" data-testid="strategy-not-ready">
            這個版本的訊號偵測還在開發中，目前工作台不會顯示策略標記。下方是將要實作的規則。
          </p>
        ) : null}

        <Section title="客戶原文">
          <ul className="flex flex-col gap-1.5">
            {strategy.original_text.map((line) => (
              <li key={line} className="border-l-2 border-accent/60 pl-3 text-[13px] text-text">
                {line}
              </li>
            ))}
          </ul>
        </Section>

        <Section title="暫定規則">
          <p className="mb-3 text-[13px] text-muted">{strategy.summary}</p>
          <div className="flex flex-col gap-4">
            {strategy.rules.map((section) => (
              <div key={section.title}>
                <h4 className="text-[13px] font-medium text-text">{section.title}</h4>
                <ol className="mt-1.5 flex list-decimal flex-col gap-1 pl-5 text-[13px] leading-relaxed text-muted marker:text-faint">
                  {section.items.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ol>
              </div>
            ))}
          </div>
        </Section>

        <Section title="參數">
          <div className="overflow-x-auto rounded-md border border-border">
            <table className="w-full min-w-[480px] border-collapse text-[13px]">
              <thead>
                <tr className="border-b border-border text-left text-xs text-muted">
                  <th className="px-3 py-2 font-medium">項目</th>
                  <th className="px-3 py-2 font-medium">設定值</th>
                  <th className="px-3 py-2 font-medium">說明</th>
                </tr>
              </thead>
              <tbody>
                {strategy.parameters.map((parameter) => (
                  <tr key={parameter.name} className="border-b border-border last:border-b-0">
                    <td className="px-3 py-2 whitespace-nowrap text-text">{parameter.name}</td>
                    <td className="tabular px-3 py-2 whitespace-nowrap text-text">{parameter.value}</td>
                    <td className="px-3 py-2 text-muted">{parameter.note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-xs text-faint">
            停損與停利屬於成交規則，不是策略的一部分，在建立回測時設定。這個策略不使用任何技術指標。
          </p>
        </Section>
      </div>
    </article>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <h3 className="mb-2 text-xs font-medium tracking-wide text-muted">{title}</h3>
      {children}
    </section>
  )
}
