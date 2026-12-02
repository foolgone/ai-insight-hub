import { describe, expect, it } from 'vitest'
import { render } from '@testing-library/react'
import { knowledgeKeys } from '../hooks/useKnowledge'
import { toCsv } from './download'
import { parseEventChunk } from './taskStream'
import { Markdown } from '../components/common/Markdown'

describe('Phase 1-A frontend P1 fixes', () => {
  it('P1-13: knowledgeKeys.coverage includes params for time-window cache separation', () => {
    expect(knowledgeKeys.coverage('ds-1', { days: 7 })).not.toEqual(
      knowledgeKeys.coverage('ds-1', { days: 30 })
    )
    expect(knowledgeKeys.coverage('ds-1', { days: 14 })).toEqual([
      'knowledge',
      'coverage',
      'ds-1',
      { days: 14 },
    ])
  })

  it('P1-14: parseEventChunk handles CRLF frames cleanly', () => {
    const parsed = parseEventChunk('event: tasks\r\ndata: {"items":[]}')
    expect(parsed).toEqual({ event: 'tasks', data: '{"items":[]}' })
  })

  it('P1-16: Markdown renders inline code without block class and fenced code inside pre', () => {
    const { container } = render(
      <Markdown>{'使用 `inline_fn()` 或：\n\n```js\nconst a = 1\n```'}</Markdown>
    )
    const codes = container.querySelectorAll('code')
    expect(codes.length).toBe(2)
    expect(codes[0].className).not.toContain('block')
    expect(codes[1].parentElement?.tagName).toBe('PRE')
  })

  it('P1-17: toCsv neutralizes Excel formula injection prefixes', () => {
    const csv = toCsv([
      ['标题', '公式'],
      ['正常', '=CMD("calc")'],
      ['加号', '+1+1'],
      ['减号', '-2+3'],
      ['艾特', '@SUM(A1:A2)'],
    ])
    expect(csv).toContain(`"'=CMD(""calc"")"`)
    expect(csv).toContain(`"'+1+1"`)
    expect(csv).toContain(`"'-2+3"`)
    expect(csv).toContain(`"'@SUM(A1:A2)"`)
    expect(csv).toContain(`"正常"`)
  })
})
