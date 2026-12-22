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
  it('一级页面显示页面名', () => {
    renderAt('/data-sources')
    expect(screen.getByText('数据源管理')).toBeInTheDocument()
    expect(screen.queryByText('详情')).toBeNull()
  })

  it('详情页显示父级链接与「详情」', () => {
    renderAt('/quality-assessment/abc')
    expect(screen.getByRole('link', { name: '质量评估' })).toHaveAttribute(
      'href',
      '/quality-assessment'
    )
    expect(screen.getByText('详情')).toBeInTheDocument()
  })

  it('根路径不渲染面包屑', () => {
    const { container } = renderAt('/')
    expect(container.querySelector('nav')).toBeNull()
  })

  it('RAG 评测与审计日志显示中文面包屑', () => {
    const { unmount } = renderAt('/rag-evaluations')
    expect(screen.getByText('RAG 评测')).toBeInTheDocument()
    unmount()
    renderAt('/audit-logs')
    expect(screen.getByText('审计日志')).toBeInTheDocument()
  })

  it('单题调试与可观测页面显示语义化面包屑', () => {
    const { unmount } = renderAt('/rag-evaluations/playground')
    expect(screen.getByRole('link', { name: 'RAG 评测' })).toHaveAttribute(
      'href',
      '/rag-evaluations'
    )
    expect(screen.getByText('单题调试')).toBeInTheDocument()
    unmount()
    const { unmount: unmountReview } = renderAt('/data-cleaning/review')
    expect(screen.getByRole('link', { name: '数据清洗' })).toHaveAttribute('href', '/data-cleaning')
    expect(screen.getByText('清洗结果与人工筛选')).toBeInTheDocument()
    unmountReview()
    renderAt('/observability')
    expect(screen.getByText('监控与链路')).toBeInTheDocument()
  })
})
