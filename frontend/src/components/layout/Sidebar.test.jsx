import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { Sidebar } from './Sidebar'
import { useUiStore } from '../../stores/uiStore'

const ORIGINAL_MATCH_MEDIA = window.matchMedia
const ORIGINAL_SCROLL_INTO_VIEW = HTMLElement.prototype.scrollIntoView

function mockMatchMedia(matcher) {
  window.matchMedia = vi.fn().mockImplementation(query => ({
    matches: typeof matcher === 'function' ? matcher(query) : matcher,
    media: query,
    onchange: null,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    addListener: vi.fn(),
    removeListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }))
}

function renderSidebar(path = '/dashboard') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Sidebar />
    </MemoryRouter>
  )
}

describe('Sidebar', () => {
  beforeEach(() => {
    localStorage.clear()
    useUiStore.setState({ sidebarCollapsed: false, mobileSidebarOpen: false })
  })

  afterEach(() => {
    window.matchMedia = ORIGINAL_MATCH_MEDIA
    HTMLElement.prototype.scrollIntoView = ORIGINAL_SCROLL_INTO_VIEW
    useUiStore.setState({ sidebarCollapsed: false, mobileSidebarOpen: false })
  })

  it('按工作流分组渲染一级导航，支持单题调试入口与内置示范折叠', async () => {
    mockMatchMedia(false)
    renderSidebar()

    expect(screen.getByRole('navigation', { name: '主菜单' })).toBeInTheDocument()
    for (const groupLabel of ['考题准备', 'RAG 体检与优化', '历史业务质检']) {
      expect(screen.getByText(groupLabel)).toBeInTheDocument()
    }
    for (const label of [
      '数据概览',
      '数据源管理',
      '数据清洗',
      '清洗结果与人工筛选',
      'QA 数据集',
      'RAG 评测',
      '单题调试',
      '监控与链路',
      '质量评估',
      '知识库',
      '报告中心',
      '账号与设置',
    ]) {
      expect(screen.getByRole('link', { name: label })).toBeInTheDocument()
    }
    expect(screen.getByRole('link', { name: '账号与设置' })).toHaveAttribute('href', '/settings')
    expect(screen.getByRole('link', { name: '清洗结果与人工筛选' })).toHaveAttribute(
      'href',
      '/data-cleaning/review'
    )
    expect(screen.getByRole('link', { name: '单题调试' })).toHaveAttribute(
      'href',
      '/rag-evaluations/playground'
    )

    const toggleBtn = screen.getByRole('button', { name: /内置示范与系统/ })
    expect(toggleBtn).toHaveAttribute('aria-expanded', 'true')
    await userEvent.click(toggleBtn)
    expect(toggleBtn).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('link', { name: '知识库' })).toBeNull()
  })

  it('折叠后隐藏文字并切换按钮语义', async () => {
    mockMatchMedia(false)
    renderSidebar()

    await userEvent.click(screen.getByRole('button', { name: '折叠侧边栏' }))

    expect(useUiStore.getState().sidebarCollapsed).toBe(true)
    expect(screen.queryByText('数据源管理')).toBeNull()
    expect(screen.getByRole('button', { name: '展开侧边栏' })).toBeInTheDocument()
  })

  it('访问 /data-cleaning/review 时不高亮数据清洗', () => {
    mockMatchMedia(false)
    renderSidebar('/data-cleaning/review')

    const reviewLink = screen.getByRole('link', { name: '清洗结果与人工筛选' })
    const cleaningLink = screen.getByRole('link', { name: '数据清洗' })
    expect(reviewLink).toHaveAttribute('aria-current', 'page')
    expect(cleaningLink).not.toHaveAttribute('aria-current', 'page')
  })

  it('访问 /settings 时高亮账号与设置', () => {
    mockMatchMedia(false)
    renderSidebar('/settings')

    expect(screen.getByRole('link', { name: '账号与设置' })).toHaveAttribute('aria-current', 'page')
  })

  it('移动端抽屉可关闭', () => {
    mockMatchMedia(query => query === '(max-width: 767px)')
    renderSidebar()
    act(() => {
      useUiStore.setState({ mobileSidebarOpen: true })
    })

    fireEvent.click(screen.getByRole('button', { name: '关闭菜单' }))

    expect(useUiStore.getState().mobileSidebarOpen).toBe(false)
  })

  it('矮视口下导航区独立滚动，品牌区固定且自动将激活项滚入可视区', () => {
    const scrollIntoViewMock = vi.fn()
    HTMLElement.prototype.scrollIntoView = scrollIntoViewMock
    mockMatchMedia(false)

    renderSidebar('/settings')

    const nav = screen.getByRole('navigation', { name: '主菜单' })
    expect(nav.className).toContain('min-h-0')
    expect(nav.className).toContain('flex-1')
    expect(nav.className).toContain('overflow-y-auto')

    const brandHeader = screen.getByText('AI Insight Hub').closest('div').parentElement
    expect(brandHeader.className).toContain('shrink-0')

    expect(scrollIntoViewMock).toHaveBeenCalledWith({
      block: 'nearest',
      inline: 'nearest',
    })
  })
})
