const CAPABILITIES = [
  { index: '01', label: '数据清洗', note: '对话、录音转写与文本结构化筛选' },
  { index: '02', label: 'RAG 评测', note: '检索与生成分层体检、基线回归' },
  { index: '03', label: '质量与洞察', note: '5 维质检、人工复核与痛点归因' },
]

/**
 * 认证页共享左右分栏布局：收窄品牌栏、放大居中表单卡，提升首屏聚焦度与可读性。
 * @param {{ eyebrow: string, title: string, subtitle?: string, children: import('react').ReactNode }} props
 */
export function AuthShell({ eyebrow, title, subtitle, children }) {
  return (
    <div className="grid min-h-screen bg-gray-50 lg:grid-cols-[420px_1fr] xl:grid-cols-[460px_1fr]">
      {/* 左：紧凑品牌侧栏 */}
      <aside className="relative hidden flex-col justify-center gap-8 overflow-hidden border-r border-gray-200 bg-gradient-to-br from-primary-50/90 via-white to-info-50/80 px-10 py-12 text-gray-900 lg:flex">
        <div
          className="grid-paper pointer-events-none absolute inset-0 opacity-80"
          aria-hidden="true"
        />
        <div className="editorial-glow pointer-events-none absolute inset-0" aria-hidden="true" />

        <div className="relative flex items-center gap-3">
          <div className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-primary-600 font-display text-[13px] font-semibold leading-none text-white shadow-sm">
            AI
          </div>
          <div>
            <p className="font-display text-[15px] font-semibold leading-tight text-gray-900">
              AI Insight Hub
            </p>
            <p className="mt-0.5 text-[11px] font-medium uppercase tracking-[0.14em] text-gray-600">
              Conversation Intelligence
            </p>
          </div>
        </div>

        <div className="relative">
          <p className="text-xs font-semibold uppercase tracking-[0.14em] text-primary-700">
            RAG Evaluation &amp; Insight
          </p>
          <h1 className="mt-4 font-display text-[36px] font-semibold leading-[1.18] tracking-tight text-gray-900 xl:text-[40px]">
            把对话，
            <br />
            变成可读的信号<span className="text-primary-600">。</span>
          </h1>
          <p className="mt-4 text-sm leading-relaxed text-gray-700">
            从原始客服对话到质量评估、知识沉淀与经营洞察——一条可回溯的数据链路，让每一个结论都有据可查。
          </p>
        </div>

        <div className="relative space-y-3 border-t border-gray-200 pt-6">
          {CAPABILITIES.map(item => (
            <div
              key={item.index}
              className="flex items-start gap-3.5 rounded-xl border border-gray-200 bg-white/95 p-3.5 shadow-sm"
            >
              <span className="mt-0.5 font-mono text-xs font-semibold tracking-wider text-primary-700">
                {item.index}
              </span>
              <div className="min-w-0">
                <p className="font-display text-sm font-semibold text-gray-900">{item.label}</p>
                <p className="mt-0.5 text-xs leading-relaxed text-gray-600">{item.note}</p>
              </div>
            </div>
          ))}
        </div>
      </aside>

      {/* 右：居中主表单舞台 */}
      <main className="flex flex-col items-center justify-center px-6 py-10 sm:px-10">
        <div className="w-full max-w-[460px] rounded-2xl border border-gray-200 bg-white p-8 shadow-md sm:p-9">
          <div className="mb-7 flex items-center gap-3 lg:hidden">
            <div className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-primary-600 font-display text-[13px] font-semibold leading-none text-white">
              AI
            </div>
            <span className="font-display text-base font-semibold text-gray-900">
              AI Insight Hub
            </span>
          </div>

          <p className="text-xs font-semibold uppercase tracking-[0.12em] text-primary-700">
            {eyebrow}
          </p>
          <h2 className="mt-2 font-display text-2xl font-semibold tracking-tight text-gray-900">
            {title}
          </h2>
          {subtitle ? (
            <p className="mt-1.5 text-sm leading-relaxed text-gray-600">{subtitle}</p>
          ) : null}

          {children}
        </div>
      </main>
    </div>
  )
}
