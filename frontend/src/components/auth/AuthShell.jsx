import { motion } from 'framer-motion'

const CAPABILITIES = [
  { index: '01', label: '清洗', note: '去重、补全、结构化' },
  { index: '02', label: '评估', note: '5 维质量与人工复核' },
  { index: '03', label: '洞察', note: '意图、情感与痛点' },
]

/**
 * 认证页共享左右分栏布局（编辑部风格）。
 * @param {{ eyebrow: string, title: string, subtitle?: string, children: import('react').ReactNode }} props
 */
export function AuthShell({ eyebrow, title, subtitle, children }) {
  return (
    <div className="grid min-h-screen bg-gray-50 lg:grid-cols-[1.05fr_0.95fr]">
      {/* 左：浅色淡蓝品牌主张面板 */}
      <aside className="relative hidden flex-col justify-between overflow-hidden border-r border-gray-200/80 bg-gradient-to-br from-primary-50/90 via-white to-info-50/80 p-12 text-gray-900 lg:flex">
        <div
          className="grid-paper pointer-events-none absolute inset-0 opacity-80"
          aria-hidden="true"
        />
        <div className="editorial-glow pointer-events-none absolute inset-0" aria-hidden="true" />
        <div className="relative flex items-center gap-3">
          <div className="grid h-9 w-9 place-items-center rounded-xl bg-primary-500 font-display text-[13px] font-semibold leading-none text-white shadow-sm">
            AI
          </div>
          <div>
            <p className="font-display text-[15px] font-semibold leading-tight text-gray-900">
              AI Insight Hub
            </p>
            <p className="mt-0.5 text-[10px] font-medium uppercase tracking-[0.16em] text-gray-400">
              Conversation Intelligence
            </p>
          </div>
        </div>

        <motion.div
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.4, ease: 'easeOut' }}
          className="relative max-w-xl"
        >
          <p className="text-xs font-medium uppercase tracking-[0.16em] text-primary-600">
            Customer conversation intelligence
          </p>
          <h1 className="mt-5 font-display text-[44px] font-semibold leading-[1.15] tracking-tight text-gray-900">
            把对话，
            <br />
            变成可读的信号<span className="text-primary-500">。</span>
          </h1>
          <p className="mt-5 max-w-md text-sm leading-relaxed text-gray-600">
            从原始客服对话到质量评估、知识沉淀与经营洞察——一条可回溯的数据链路，
            让每一个结论都有据可查。
          </p>
        </motion.div>

        <div className="relative grid grid-cols-3 gap-4 border-t border-gray-200/80 pt-6">
          {CAPABILITIES.map(item => (
            <div
              key={item.index}
              className="rounded-xl border border-gray-200/70 bg-white/80 p-4 shadow-sm backdrop-blur-sm"
            >
              <p className="font-mono text-[11px] font-semibold tracking-wider text-primary-500">
                {item.index}
              </p>
              <p className="mt-1.5 font-display text-base font-semibold text-gray-900">
                {item.label}
              </p>
              <p className="mt-1 text-xs leading-relaxed text-gray-500">{item.note}</p>
            </div>
          ))}
        </div>
      </aside>

      {/* 右：表单区 */}
      <main className="flex flex-col justify-center px-6 py-12 sm:px-12 lg:px-16">
        <div className="mx-auto w-full max-w-[420px] rounded-2xl border border-gray-200/80 bg-white p-8 shadow-md">
          <div className="mb-8 flex items-center gap-3 lg:hidden">
            <div className="grid h-9 w-9 place-items-center rounded-xl bg-primary-500 font-display text-[13px] font-semibold leading-none text-white">
              AI
            </div>
            <span className="font-display text-base font-semibold text-gray-900">
              AI Insight Hub
            </span>
          </div>

          <p className="eyebrow">{eyebrow}</p>
          <h2 className="mt-2 font-display text-2xl font-semibold tracking-tight text-gray-900">
            {title}
          </h2>
          {subtitle ? <p className="mt-1.5 text-sm text-gray-500">{subtitle}</p> : null}

          {children}
        </div>
      </main>
    </div>
  )
}
