const CAPABILITIES = [
  { index: '01', label: '数据清洗', note: '对话、录音转写与文本结构化筛选' },
  { index: '02', label: 'RAG 评测', note: '检索与生成分层体检、基线回归' },
  { index: '03', label: '质量与洞察', note: '5 维质检、人工复核与痛点归因' },
]

/**
 * 认证页共享左右分栏布局：45% / 55% 比例分栏，左右内容各自居中限宽，兼顾宽屏平衡感与表单聚焦度。
 * @param {{ eyebrow: string, title: string, subtitle?: string, compact?: boolean, children: import('react').ReactNode }} props
 */
export function AuthShell({ eyebrow, title, subtitle, compact = false, children }) {
  return (
    <div className="grid min-h-screen bg-gray-50 lg:grid-cols-[0.9fr_1.1fr]">
      {/* 左：品牌侧栏（45% 比例，内部居中限宽） */}
      <aside className="relative hidden flex-col justify-center overflow-hidden border-r border-gray-200 bg-gradient-to-br from-primary-50/90 via-white to-info-50/80 px-10 py-12 text-gray-900 lg:flex xl:px-14">
        <div
          className="grid-paper pointer-events-none absolute inset-0 opacity-80"
          aria-hidden="true"
        />
        <div className="editorial-glow pointer-events-none absolute inset-0" aria-hidden="true" />

        <div className="relative mx-auto flex w-full max-w-[480px] flex-col gap-8">
          <div className="flex items-center gap-3">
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

          <div>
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

          <div className="space-y-3 border-t border-gray-200 pt-6">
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
        </div>
      </aside>

      {/* 右：居中主表单舞台 */}
      <main
        className={
          compact
            ? 'flex flex-col items-center justify-center px-6 py-5 sm:px-10 sm:py-6'
            : 'flex flex-col items-center justify-center px-6 py-10 sm:px-10'
        }
      >
        <div
          className={
            compact
              ? 'w-full max-w-[460px] rounded-2xl border border-gray-200 bg-white px-7 py-6 shadow-md sm:px-8 sm:py-6 xl:max-w-[480px]'
              : 'w-full max-w-[460px] rounded-2xl border border-gray-200 bg-white p-8 shadow-md sm:p-10 xl:max-w-[480px]'
          }
        >
          <div
            className={
              compact
                ? 'mb-4 flex items-center gap-3 lg:hidden'
                : 'mb-7 flex items-center gap-3 lg:hidden'
            }
          >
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
          <h2
            className={
              compact
                ? 'mt-1 font-display text-2xl font-semibold tracking-tight text-gray-900'
                : 'mt-2 font-display text-2xl font-semibold tracking-tight text-gray-900'
            }
          >
            {title}
          </h2>
          {subtitle ? (
            <p
              className={
                compact
                  ? 'mt-1 text-sm leading-relaxed text-gray-600'
                  : 'mt-1.5 text-sm leading-relaxed text-gray-600'
              }
            >
              {subtitle}
            </p>
          ) : null}

          {children}
        </div>
      </main>
    </div>
  )
}
