import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import QaDatasets from './index'
import {
  archiveQaDatasetVersion,
  createQaDataset,
  createQaDatasetVersion,
  deleteQaDataset,
  deleteQaDatasetItem,
  deleteQaDatasetVersion,
  generateQaDatasetDraft,
  getQaDataset,
  getQaDatasetStats,
  importQaDatasetItems,
  listAllQaDatasetItems,
  listQaDatasetItems,
  listQaDatasets,
  publishQaDatasetVersion,
  updateQaDatasetItem,
} from '../../api/qaDatasets'
import { listDataSources } from '../../api/datasources'
import { notify } from '../../lib/toast'
import { useAuthStore } from '../../stores/authStore'

vi.mock('../../api/datasources', () => ({
  listDataSources: vi.fn(),
}))

vi.mock('../../api/qaDatasets', () => ({
  listQaDatasets: vi.fn(),
  getQaDataset: vi.fn(),
  createQaDataset: vi.fn(),
  createQaDatasetVersion: vi.fn(),
  importQaDatasetItems: vi.fn(),
  publishQaDatasetVersion: vi.fn(),
  archiveQaDatasetVersion: vi.fn(),
  deleteQaDatasetVersion: vi.fn(),
  deleteQaDataset: vi.fn(),
  generateQaDatasetDraft: vi.fn(),
  listAllQaDatasetItems: vi.fn(),
  listQaDatasetItems: vi.fn(),
  updateQaDatasetItem: vi.fn(),
  deleteQaDatasetItem: vi.fn(),
  getQaDatasetStats: vi.fn(),
}))

const DATASET = {
  id: 'ds-a',
  name: '售后政策评测集',
  description: '退款/发货/发票',
  source_type: 'mixed',
  created_at: '2026-11-20T10:00:00Z',
  updated_at: '2026-11-27T09:00:00Z',
}

const VERSION_DRAFT = {
  id: 'v2',
  dataset_id: 'ds-a',
  version: 2,
  status: 'draft',
  item_count: 2,
  checksum: null,
  note: '补充退款时效',
  published_at: null,
  created_at: '2026-11-27T09:00:00Z',
}

const VERSION_PUBLISHED = {
  id: 'v1',
  dataset_id: 'ds-a',
  version: 1,
  status: 'published',
  item_count: 2,
  checksum: 'abc',
  note: '初始版本',
  published_at: '2026-11-26T09:00:00Z',
  created_at: '2026-11-25T09:00:00Z',
}

const DETAIL = { ...DATASET, versions: [VERSION_DRAFT, VERSION_PUBLISHED] }

const STATS = {
  dataset_id: 'ds-a',
  version_id: 'v2',
  item_count: 2,
  split_counts: { train: 0, valid: 0, test: 2 },
  category_counts: { 售后: 2 },
  evidence: { with_evidence: 1, without_evidence: 1, coverage_rate: 0.5 },
}

const ITEMS = {
  items: [
    {
      id: 'i1',
      item_key: 'Q1',
      query: '退款多久到账？',
      gold_answer: '3-5 个工作日',
      gold_evidence: [],
      category: '售后',
      difficulty: 'easy',
      source: null,
      split: 'test',
      metadata: {},
      created_at: '2026-11-27T09:00:00Z',
    },
  ],
  pagination: { page: 1, limit: 10, total: 1, pages: 1 },
}

function LocationProbe() {
  const location = useLocation()
  return <span data-testid="location">{`${location.pathname}${location.search}`}</span>
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <QaDatasets />
        <LocationProbe />
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('QaDatasetsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useAuthStore.setState({ user: { id: 'u1', role: 'admin', name: 'T' } })
    listQaDatasets.mockResolvedValue({
      items: [DATASET],
      pagination: { page: 1, limit: 20, total: 1, pages: 1 },
    })
    getQaDataset.mockResolvedValue(DETAIL)
    getQaDatasetStats.mockResolvedValue(STATS)
    listQaDatasetItems.mockResolvedValue(ITEMS)
  })

  afterEach(() => {
    useAuthStore.setState({ user: null })
  })

  it('展示数据集、版本和条目，draft 可导入/发布/编辑', async () => {
    renderPage()

    expect(await screen.findByRole('heading', { name: 'QA 数据集' })).toBeInTheDocument()
    expect(await screen.findByText('售后政策评测集')).toBeInTheDocument()
    expect(await screen.findByText('v2')).toBeInTheDocument()
    expect(await screen.findByText('退款多久到账？')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '导入 JSON' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '发布版本' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '编辑 Q1' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '删除 Q1' })).toBeInTheDocument()
  })

  it('空列表展示页面内 CTA，并可创建数据集', async () => {
    const user = userEvent.setup()
    listQaDatasets.mockResolvedValue({
      items: [],
      pagination: { page: 1, limit: 20, total: 0, pages: 0 },
    })
    createQaDataset.mockResolvedValue({ ...DATASET, id: 'ds-new', name: '新数据集' })

    renderPage()

    expect(await screen.findByText('还没有 QA 数据集')).toBeInTheDocument()
    await user.click(screen.getAllByRole('button', { name: '新建数据集' })[0])
    expect(await screen.findByRole('dialog', { name: '新建 QA 数据集' })).toBeInTheDocument()
    await user.type(screen.getByLabelText('数据集名称'), '新数据集')
    await user.click(screen.getByRole('button', { name: '创建数据集' }))

    await waitFor(() =>
      expect(createQaDataset).toHaveBeenCalledWith({
        name: '新数据集',
        description: null,
        source_type: 'mixed',
      })
    )
  })

  it('从旧版本复制时提交 from_version_id', async () => {
    const user = userEvent.setup()
    createQaDatasetVersion.mockResolvedValue({
      ...VERSION_DRAFT,
      id: 'v3',
      version: 3,
      note: null,
    })
    renderPage()
    await screen.findByText('退款多久到账？')

    await user.click(screen.getByRole('button', { name: '新建版本' }))
    expect(await screen.findByRole('dialog', { name: '新建草稿版本' })).toBeInTheDocument()
    await user.click(screen.getByRole('combobox', { name: '复制自版本' }))
    await user.click(screen.getByRole('option', { name: /v1 · 已发布 · 2 条/ }))
    await user.click(screen.getByRole('button', { name: '创建草稿' }))

    await waitFor(() =>
      expect(createQaDatasetVersion).toHaveBeenCalledWith('ds-a', {
        note: null,
        from_version_id: 'v1',
      })
    )
  })

  it('导入 JSON 解析失败不提交，后端校验错误显示行号', async () => {
    const user = userEvent.setup()
    importQaDatasetItems.mockRejectedValue({
      code: 'QA_DATASET_IMPORT_INVALID',
      details: {
        errors: [{ index: 2, field: 'item_key', message: '版本内已存在：Q1' }],
      },
    })
    renderPage()
    await screen.findByText('退款多久到账？')

    await user.click(screen.getByRole('button', { name: '导入 JSON' }))
    const textarea = await screen.findByLabelText('JSON 条目')
    await user.click(textarea)
    await user.paste('{bad json')
    await user.click(screen.getByRole('button', { name: '校验并导入' }))
    expect(await screen.findByText(/JSON 解析失败/)).toBeInTheDocument()
    expect(importQaDatasetItems).not.toHaveBeenCalled()

    await user.clear(textarea)
    await user.click(textarea)
    await user.paste('[{"item_key":"Q1","query":"q"}]')
    await user.click(screen.getByRole('button', { name: '校验并导入' }))

    expect(await screen.findByText('版本内已存在：Q1')).toBeInTheDocument()
    expect(screen.getByText('item_key')).toBeInTheDocument()
    expect(importQaDatasetItems).toHaveBeenCalledWith('ds-a', 'v2', [
      { item_key: 'Q1', query: 'q' },
    ])
  })

  it('发布版本需二次确认并调用发布接口', async () => {
    const user = userEvent.setup()
    publishQaDatasetVersion.mockResolvedValue({
      ...VERSION_DRAFT,
      status: 'published',
      published_at: '2026-11-27T10:00:00Z',
    })
    renderPage()
    await screen.findByText('退款多久到账？')

    await user.click(screen.getByRole('button', { name: '发布版本' }))
    expect(await screen.findByRole('dialog', { name: '发布版本 v2' })).toBeInTheDocument()
    expect(screen.getByText(/发布后不可撤销/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '确认发布' }))

    await waitFor(() => expect(publishQaDatasetVersion).toHaveBeenCalledWith('ds-a', 'v2'))
  })

  it('已发布版本只读：不显示导入/发布/编辑', async () => {
    getQaDataset.mockResolvedValue({ ...DATASET, versions: [VERSION_PUBLISHED] })
    renderPage()

    expect(await screen.findByText('已发布 · 不可变')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '导入 JSON' })).toBeNull()
    expect(screen.queryByRole('button', { name: '发布版本' })).toBeNull()
    expect(screen.queryByRole('button', { name: '编辑 Q1' })).toBeNull()
    expect(await screen.findByText('只读')).toBeInTheDocument()
  })

  it('draft 条目可编辑并提交安全字段', async () => {
    const user = userEvent.setup()
    updateQaDatasetItem.mockResolvedValue({
      ...ITEMS.items[0],
      query: '退款多久到账？更新版',
    })
    renderPage()
    await screen.findByText('退款多久到账？')

    await user.click(screen.getByRole('button', { name: '编辑 Q1' }))
    expect(await screen.findByRole('dialog', { name: '编辑条目 · Q1' })).toBeInTheDocument()
    const queryInput = screen.getByLabelText('Query')
    await user.clear(queryInput)
    await user.type(queryInput, '退款多久到账？更新版')
    await user.click(screen.getByRole('button', { name: '保存' }))

    await waitFor(() =>
      expect(updateQaDatasetItem).toHaveBeenCalledWith(
        'ds-a',
        'v2',
        'i1',
        expect.objectContaining({
          query: '退款多久到账？更新版',
          split: 'test',
        })
      )
    )
  })

  it('导入成功后刷新统计与条目', async () => {
    const user = userEvent.setup()
    importQaDatasetItems.mockResolvedValue({ imported: 1, version_item_count: 3 })
    renderPage()
    await screen.findByText('退款多久到账？')

    await user.click(screen.getByRole('button', { name: '导入 JSON' }))
    const textarea = await screen.findByLabelText('JSON 条目')
    await user.click(textarea)
    await user.paste('[{"item_key":"Q2","query":"发货多久？"}]')
    await user.click(screen.getByRole('button', { name: '校验并导入' }))

    await waitFor(() =>
      expect(importQaDatasetItems).toHaveBeenCalledWith('ds-a', 'v2', [
        { item_key: 'Q2', query: '发货多久？' },
      ])
    )
  })

  it('删除 draft 条目需确认并调用删除接口', async () => {
    const user = userEvent.setup()
    deleteQaDatasetItem.mockResolvedValue(undefined)
    renderPage()
    await screen.findByText('退款多久到账？')

    await user.click(screen.getByRole('button', { name: '删除 Q1' }))
    await user.click(await screen.findByRole('button', { name: '删除' }))

    await waitFor(() => expect(deleteQaDatasetItem).toHaveBeenCalledWith('ds-a', 'v2', 'i1'))
  })

  it('搜索按名称调用列表接口', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('售后政策评测集')

    await user.type(screen.getByLabelText('搜索数据集名称'), '退款')
    await user.click(screen.getByRole('button', { name: '搜索' }))

    await waitFor(() =>
      expect(listQaDatasets).toHaveBeenLastCalledWith(
        expect.objectContaining({ keyword: '退款', page: 1 })
      )
    )
  })

  it('已发布版本可直接带版本参数发起评测', async () => {
    const user = userEvent.setup()
    getQaDataset.mockResolvedValue({ ...DATASET, versions: [VERSION_PUBLISHED] })
    renderPage()
    await screen.findByText('已发布 · 不可变')

    await user.click(screen.getByRole('button', { name: '发起评测' }))

    expect(screen.getByTestId('location')).toHaveTextContent(
      '/rag-evaluations?action=create&dataset_id=ds-a&dataset_version_id=v1'
    )
  })

  it('viewer 只读：不显示创建/导入/编辑/删除', async () => {
    useAuthStore.setState({ user: { id: 'u2', role: 'viewer', name: 'V' } })
    renderPage()

    expect(await screen.findByText('售后政策评测集')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '新建数据集' })).toBeNull()
    expect(screen.queryByRole('button', { name: '导入 JSON' })).toBeNull()
    expect(screen.queryByRole('button', { name: '编辑 Q1' })).toBeNull()
    expect(screen.queryByRole('button', { name: '删除 Q1' })).toBeNull()
    expect(screen.queryByRole('button', { name: '删除数据集' })).toBeNull()
    expect(screen.queryByRole('button', { name: '删除草稿' })).toBeNull()
    expect(screen.queryByRole('button', { name: '归档版本' })).toBeNull()
    expect(screen.queryByRole('button', { name: '自动生成草稿' })).toBeNull()
  })

  it('编辑条目支持新增、校验并保存 gold_evidence', async () => {
    const user = userEvent.setup()
    updateQaDatasetItem.mockResolvedValue({ id: 'i1', item_key: 'Q1' })
    renderPage()
    await screen.findByText('退款多久到账？')

    await user.click(screen.getByRole('button', { name: '编辑 Q1' }))
    await user.click(screen.getByRole('button', { name: '新增证据' }))

    const textInputs = screen.getAllByPlaceholderText('输入原文摘录（至少 10 个字符）')
    const evidenceInput = textInputs[textInputs.length - 1]
    await user.type(evidenceInput, '太短')
    await user.click(screen.getByRole('button', { name: '保存' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/证据正文至少需要 10 个字符/)

    await user.clear(evidenceInput)
    await user.type(evidenceInput, '补充的售后退款规则说明原文内容超过十个字。')
    const docInputs = screen.getAllByPlaceholderText('doc-refund')
    const pageInputs = screen.getAllByPlaceholderText('1')
    await user.type(docInputs[docInputs.length - 1], 'doc-2')
    await user.type(pageInputs[pageInputs.length - 1], '3')
    await user.click(screen.getByRole('button', { name: '保存' }))

    await waitFor(() =>
      expect(updateQaDatasetItem).toHaveBeenCalledWith(
        'ds-a',
        'v2',
        'i1',
        expect.objectContaining({
          gold_evidence: expect.arrayContaining([
            expect.objectContaining({
              evidence_text: '补充的售后退款规则说明原文内容超过十个字。',
              document_id: 'doc-2',
              page_number: 3,
            }),
          ]),
        })
      )
    )
  })

  it('导入弹窗支持 CSV 切换、自动列映射并导入', async () => {
    const user = userEvent.setup()
    importQaDatasetItems.mockResolvedValue({ imported: 1, total_items: 2 })
    renderPage()
    await user.click(await screen.findByRole('button', { name: '导入 JSON' }))
    await user.click(screen.getByRole('tab', { name: 'CSV 导入（列映射）' }))
    await user.click(screen.getByRole('button', { name: '填入模板' }))

    expect(screen.getByText(/识别到 10 列，共 1 条数据/)).toBeInTheDocument()
    expect(screen.getByLabelText('映射 item_key')).toHaveValue('item_key')
    expect(screen.getByLabelText('映射 query')).toHaveValue('query')

    await user.click(screen.getByRole('button', { name: '校验并导入' }))

    await waitFor(() =>
      expect(importQaDatasetItems).toHaveBeenCalledWith('ds-a', 'v2', [
        expect.objectContaining({
          item_key: 'Q001',
          query: '退款多久到账？',
          gold_evidence: [
            expect.objectContaining({
              evidence_text: '退款将在审核通过后 3-5 个工作日内原路退回。',
              document_id: 'doc-refund',
              page_number: 1,
            }),
          ],
        }),
      ])
    )
  })

  it('已发布版本支持确认归档', async () => {
    const user = userEvent.setup()
    getQaDataset.mockResolvedValue({ ...DATASET, versions: [VERSION_PUBLISHED] })
    archiveQaDatasetVersion.mockResolvedValue({ ...VERSION_PUBLISHED, status: 'archived' })
    renderPage()
    await screen.findByText('已发布 · 不可变')

    await user.click(screen.getByRole('button', { name: '归档版本' }))
    await user.click(await screen.findByRole('button', { name: '确认归档' }))

    await waitFor(() => expect(archiveQaDatasetVersion).toHaveBeenCalledWith('ds-a', 'v1'))
  })

  it('草稿版本支持确认删除', async () => {
    const user = userEvent.setup()
    deleteQaDatasetVersion.mockResolvedValue(undefined)
    renderPage()

    await user.click(await screen.findByRole('button', { name: '删除草稿' }))
    await user.click(await screen.findByRole('button', { name: '确认删除' }))

    await waitFor(() => expect(deleteQaDatasetVersion).toHaveBeenCalledWith('ds-a', 'v2'))
  })

  it('删除当前选中数据集后清空选中态并切到剩余首项；409 冲突展示后端细分原因', async () => {
    const user = userEvent.setup()
    const errorSpy = vi.spyOn(notify, 'error').mockImplementation(() => {})
    const datasetB = { ...DATASET, id: 'ds-b', name: '物流政策评测集' }
    listQaDatasets.mockResolvedValueOnce({
      items: [DATASET, datasetB],
      pagination: { page: 1, limit: 20, total: 2, pages: 1 },
    })
    listQaDatasets.mockResolvedValue({
      items: [datasetB],
      pagination: { page: 1, limit: 20, total: 1, pages: 1 },
    })
    getQaDataset.mockImplementation(async id =>
      id === 'ds-b'
        ? { ...datasetB, versions: [] }
        : { ...DATASET, versions: [VERSION_DRAFT, VERSION_PUBLISHED] }
    )

    // 先验证 409 细分提示不被 errorMessages 默认文案覆盖
    deleteQaDataset.mockRejectedValueOnce({
      status: 409,
      code: 'QA_DATASET_IMMUTABLE',
      message: '数据集已被评测记录引用，请改用版本归档',
    })
    renderPage()
    await user.click(await screen.findByRole('button', { name: '删除数据集' }))
    await user.click(await screen.findByRole('button', { name: '确认删除' }))
    await waitFor(() =>
      expect(errorSpy).toHaveBeenCalledWith('数据集已被评测记录引用，请改用版本归档')
    )

    // 再验证删除成功后清空选中态并切换到 ds-b，不再请求已删 ds-a
    deleteQaDataset.mockResolvedValueOnce(undefined)
    getQaDataset.mockClear()
    await user.click(screen.getByRole('button', { name: '删除数据集' }))
    await user.click(await screen.findByRole('button', { name: '确认删除' }))

    await waitFor(() => expect(deleteQaDataset).toHaveBeenCalledWith('ds-a'))
    await waitFor(() => expect(getQaDataset).toHaveBeenCalledWith('ds-b'))
    expect(getQaDataset).not.toHaveBeenCalledWith('ds-a')
    errorSpy.mockRestore()
  })

  it('草稿版本支持从对话/知识库自动生成草稿条目', async () => {
    const user = userEvent.setup()
    listDataSources.mockResolvedValue({
      items: [{ id: 'src-1', name: '电商客服示例数据源' }],
      pagination: { page: 1, limit: 100, total: 1, pages: 1 },
    })
    generateQaDatasetDraft.mockResolvedValue({
      generated: 4,
      skipped_duplicates: 1,
      skipped_invalid: 0,
      version_item_count: 5,
    })

    renderPage()
    await user.click(await screen.findByRole('button', { name: '自动生成草稿' }))
    expect(await screen.findByRole('dialog', { name: '自动生成草稿 · v2' })).toBeInTheDocument()
    await waitFor(() => expect(listDataSources).toHaveBeenCalled())

    await user.click(screen.getByRole('button', { name: '生成草稿条目' }))

    await waitFor(() =>
      expect(generateQaDatasetDraft).toHaveBeenCalledWith(
        'ds-a',
        'v2',
        expect.objectContaining({
          datasource_id: 'src-1',
          source: 'both',
          limit: 50,
          split: 'test',
        })
      )
    )
  })

  it('支持条目多维检索与版本导出 JSON/CSV', async () => {
    const user = userEvent.setup()
    listAllQaDatasetItems.mockResolvedValue([
      {
        id: 'it-1',
        item_key: 'Q01',
        query: '退货政策',
        gold_answer: '7 天无理由',
        gold_evidence: [],
        category: '售后',
        split: 'test',
      },
    ])

    renderPage()
    const input = await screen.findByLabelText('检索条目关键词')
    await user.type(input, '退货{enter}')
    await waitFor(() =>
      expect(listQaDatasetItems).toHaveBeenLastCalledWith(
        'ds-a',
        'v2',
        expect.objectContaining({ keyword: '退货' })
      )
    )

    await user.click(screen.getByRole('combobox', { name: /按 Split 筛选条目/ }))
    await user.click(await screen.findByRole('option', { name: 'train' }))
    await waitFor(() =>
      expect(listQaDatasetItems).toHaveBeenLastCalledWith(
        'ds-a',
        'v2',
        expect.objectContaining({ split: 'train' })
      )
    )

    await user.click(screen.getByRole('button', { name: '重置' }))
    await waitFor(() =>
      expect(listQaDatasetItems).toHaveBeenLastCalledWith('ds-a', 'v2', { page: 1, limit: 10 })
    )

    await user.click(screen.getByRole('button', { name: '导出 JSON' }))
    await waitFor(() => expect(listAllQaDatasetItems).toHaveBeenCalledTimes(1))
    await user.click(screen.getByRole('button', { name: '导出 CSV' }))
    await waitFor(() => expect(listAllQaDatasetItems).toHaveBeenCalledTimes(2))
  })

  it('左侧列表与右侧详情共享同一最新版本与状态徽标，发布后同步刷新', async () => {
    const user = userEvent.setup()
    let published = false
    getQaDataset.mockImplementation(async () => ({
      ...DATASET,
      versions: [
        published
          ? { ...VERSION_DRAFT, status: 'published', published_at: '2026-11-27T10:00:00Z' }
          : VERSION_DRAFT,
        VERSION_PUBLISHED,
      ],
    }))
    publishQaDatasetVersion.mockImplementation(async () => {
      published = true
      return {
        ...VERSION_DRAFT,
        status: 'published',
        published_at: '2026-11-27T10:00:00Z',
      }
    })

    renderPage()
    expect(await screen.findByText('最新 v2')).toBeInTheDocument()
    expect(screen.getAllByText('草稿').length).toBeGreaterThanOrEqual(2)

    await user.click(screen.getByRole('button', { name: '发布版本' }))
    await user.click(await screen.findByRole('button', { name: '确认发布' }))

    await waitFor(() => expect(publishQaDatasetVersion).toHaveBeenCalledWith('ds-a', 'v2'))
    expect(await screen.findByText('最新 v2')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByText('草稿')).toBeNull())
  })
})
