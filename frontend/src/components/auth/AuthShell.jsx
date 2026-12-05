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
      {/* 左：编辑部式主张面板 */}
      <aside className="relative hidden flex-col justify-between overflow-hidden bg-gray-900 p-12 text-gray-100 lg:flex">
        <div
          className="grid-paper pointer-events-none absolute inset-0 opacity-70"
          aria-hidden="true"
        />
        <div className="editorial-glow pointer-events-none absolute inset-0" aria-hidden="true" />
        <div className="relative flex items-center gap-3">
          <div className="grid h-9 w-9 place-items-center border border-white/25 font-display text-[13px] leading-none text-gray-50">
            AI
          </div>
          <div>
            <p className="font-display text-[15px] leading-tight text-gray-50">AI Insight Hub</p>
            <p className="mt-0.5 font-mono text-[9px] uppercase tracking-[0.22em] text-gray-500">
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
          <p className="font-mono text-[10px] uppercase tracking-[0.22em] text-primary-400">
            Customer conversation intelligence
          </p>
          <h1 className="mt-6 font-display text-[52px] font-normal leading-[1.08] tracking-tight text-gray-50">
            把对话，
            <br />
            变成可读的信号<span className="text-primary-500">。</span>
          </h1>
          <p className="mt-6 max-w-md text-sm leading-relaxed text-gray-400">
            从原始客服对话到质量评估、知识沉淀与经营洞察——一条可回溯的数据链路，
            让每一个结论都有据可查。
          </p>
        </motion.div>

        <div className="relative grid grid-cols-3 gap-6 border-t border-white/10 pt-6">
          {CAPABILITIES.map(item => (
            <div key={item.index} className="group">
              <p className="font-mono text-[10px] tracking-[0.18em] text-primary-400/80">
                {item.index}
              </p>
              <p className="mt-2 font-display text-lg text-gray-100">{item.label}</p>
              <p className="mt-1 text-[11px] leading-relaxed text-gray-400">{item.note}</p>
            </div>
          ))}
        </div>
      </aside>

      {/* 右：表单区 */}
      <main className="flex flex-col justify-center px-6 py-12 sm:px-12 lg:px-16">
        <div className="mx-auto w-full max-w-[380px]">
          <div className="mb-10 flex items-center gap-3 lg:hidden">
            <div className="grid h-9 w-9 place-items-center border border-gray-900 font-display text-[13px] leading-none text-gray-900">
              AI
            </div>
            <span className="font-display text-base text-gray-900">AI Insight Hub</span>
          </div>

          <p className="eyebrow">{eyebrow}</p>
          <h2 className="mt-3 font-display text-3xl font-normal tracking-tight text-gray-900">
            {title}
          </h2>
          {subtitle ? <p className="mt-2 text-sm text-gray-600">{subtitle}</p> : null}

          {children}
        </div>
      </main>
    </div>
  )
}
