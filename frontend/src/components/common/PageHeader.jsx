/**
 * 页面头部：可选编号与中文主标题同行 + 副标题 + 右侧操作（不超过 3 层，节省纵向空间）。
 * @param {{
 *   index?: string,
 *   eyebrow?: string,
 *   title: React.ReactNode,
 *   description?: React.ReactNode,
 *   actions?: React.ReactNode,
 * }} props
 */
export function PageHeader({ index, title, description, actions }) {
  return (
    <header className="flex flex-col gap-4 border-b border-gray-300 pb-5 xl:flex-row xl:flex-wrap xl:items-end xl:justify-between">
      <div className="min-w-0 flex-1 sm:min-w-[280px]">
        <div className="flex items-baseline gap-2.5">
          {index ? (
            <span
              aria-hidden="true"
              className="shrink-0 font-mono text-sm font-medium tracking-wider text-primary-600"
            >
              {index}
            </span>
          ) : null}
          <h1 className="break-keep font-display text-3xl font-normal leading-tight tracking-tight text-gray-900 sm:whitespace-nowrap lg:text-[40px]">
            {title}
          </h1>
        </div>
        {description ? (
          <p className="mt-2 max-w-[560px] text-sm leading-relaxed text-gray-600">{description}</p>
        ) : null}
      </div>
      {actions ? <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div> : null}
    </header>
  )
}
