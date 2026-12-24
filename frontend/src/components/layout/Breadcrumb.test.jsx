import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { Breadcrumb } from './Breadcrumb'

function renderAt(path) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Breadcrumb />
    </MemoryRouter>
  )
}

describe('Breadcrumb', () => {
  it('一级页面与根路径不渲染面包屑（避免与侧栏高亮和页头标题重复）', () => {
    for (const path of [
      '/',
      '/data-sources',
      '/rag-evaluations',
      '/audit-logs',
      '/observability',
    ]) {
      const { container, unmount } = renderAt(path)
      expect(container.querySelector('nav')).toBeNull()
      unmount()
    }
  })

  it('详情页显示父级链接与「详情」', () => {
    renderAt('/quality-assessment/abc')
    expect(screen.getByRole('link', { name: '质量评估' })).toHaveAttribute(
      'href',
      '/quality-assessment'
    )
    expect(screen.getByText('详情')).toBeInTheDocument()
  })

  it('二级功能页显示语义化面包屑', () => {
    const { unmount } = renderAt('/rag-evaluations/playground')
    expect(screen.getByRole('link', { name: 'RAG 评测' })).toHaveAttribute(
      'href',
      '/rag-evaluations'
    )
    expect(screen.getByText('单题调试')).toBeInTheDocument()
    unmount()
    renderAt('/data-cleaning/review')
    expect(screen.getByRole('link', { name: '数据清洗' })).toHaveAttribute('href', '/data-cleaning')
    expect(screen.getByText('清洗结果与人工筛选')).toBeInTheDocument()
  })
})
