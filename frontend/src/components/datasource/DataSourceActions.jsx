import * as DropdownMenu from '@radix-ui/react-dropdown-menu'
import { LuEye, LuMoreHorizontal, LuPencil, LuTrash2, LuUpload } from 'react-icons/lu'
import { Tooltip } from '../Tooltip'

const ITEM_CLASS =
  'flex w-full cursor-pointer items-center gap-2 rounded px-3 py-2 text-sm text-gray-700 outline-none focus:bg-gray-50'

const ACTION_BTN_CLASS =
  'inline-flex h-8 items-center gap-1.5 rounded border border-gray-300 bg-white px-2.5 text-xs font-medium text-gray-700 transition-colors hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500'

/**
 * 数据源操作区（F-204）：高频操作（详情/上传/编辑/删除）直显为图文小按钮，更多菜单保留完整入口；viewer 只保留查看。
 * @param {{
 *   datasource: Object,
 *   canWrite?: boolean,
 *   onDetail: () => void,
 *   onEdit: () => void,
 *   onUpload: () => void,
 *   onDelete: () => void,
 * }} props
 */
export function DataSourceActions({
  datasource,
  canWrite = true,
  onDetail,
  onEdit,
  onUpload,
  onDelete,
}) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <button
        type="button"
        onClick={onDetail}
        title="查看详情"
        aria-label={`查看详情：${datasource.name}`}
        className={ACTION_BTN_CLASS}
      >
        <LuEye className="h-3.5 w-3.5 text-gray-500" aria-hidden="true" />
        详情
      </button>
      {canWrite ? (
        <>
          <button
            type="button"
            onClick={onUpload}
            title="上传数据文件"
            className={ACTION_BTN_CLASS}
          >
            <LuUpload className="h-3.5 w-3.5 text-gray-500" aria-hidden="true" />
            上传文件
          </button>
          <button
            type="button"
            onClick={onEdit}
            title="编辑数据源信息"
            aria-label={`编辑数据源：${datasource.name}`}
            className={ACTION_BTN_CLASS}
          >
            <LuPencil className="h-3.5 w-3.5 text-gray-500" aria-hidden="true" />
            编辑
          </button>
          <button
            type="button"
            onClick={onDelete}
            title="删除数据源"
            aria-label={`删除数据源：${datasource.name}`}
            className="inline-flex h-8 items-center gap-1.5 rounded border border-error-200 bg-white px-2.5 text-xs font-medium text-error-600 transition-colors hover:border-error-300 hover:bg-error-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-error-500"
          >
            <LuTrash2 className="h-3.5 w-3.5" aria-hidden="true" />
            删除
          </button>
        </>
      ) : null}
      <DropdownMenu.Root>
        <Tooltip content="更多操作">
          <DropdownMenu.Trigger asChild>
            <button
              type="button"
              title="更多操作"
              aria-label={`数据源操作：${datasource.name}`}
              className="flex h-8 w-8 items-center justify-center rounded-md text-gray-500 transition-colors hover:bg-gray-100 hover:text-gray-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500"
            >
              <LuMoreHorizontal className="h-4 w-4" aria-hidden="true" />
            </button>
          </DropdownMenu.Trigger>
        </Tooltip>

        <DropdownMenu.Portal>
          <DropdownMenu.Content
            align="end"
            sideOffset={4}
            className="z-50 min-w-44 rounded-md border border-gray-200 bg-white p-1 shadow-lg focus:outline-none"
          >
            <DropdownMenu.Item onSelect={onDetail} className={ITEM_CLASS}>
              <LuEye className="h-4 w-4 text-gray-400" aria-hidden="true" />
              查看详情
            </DropdownMenu.Item>

            {canWrite ? (
              <>
                <DropdownMenu.Item onSelect={onEdit} className={ITEM_CLASS}>
                  <LuPencil className="h-4 w-4 text-gray-400" aria-hidden="true" />
                  编辑信息
                </DropdownMenu.Item>
                <DropdownMenu.Item onSelect={onUpload} className={ITEM_CLASS}>
                  <LuUpload className="h-4 w-4 text-gray-400" aria-hidden="true" />
                  上传数据
                </DropdownMenu.Item>
                <DropdownMenu.Separator className="my-1 h-px bg-gray-100" />
                <DropdownMenu.Item
                  onSelect={onDelete}
                  className="flex w-full cursor-pointer items-center gap-2 rounded px-3 py-2 text-sm text-error-600 outline-none focus:bg-error-50"
                >
                  <LuTrash2 className="h-4 w-4" aria-hidden="true" />
                  删除数据源
                </DropdownMenu.Item>
              </>
            ) : null}
          </DropdownMenu.Content>
        </DropdownMenu.Portal>
      </DropdownMenu.Root>
    </div>
  )
}
