import { expect, test } from '@playwright/test'
import { loginViaUi } from './fixtures'

const PAGES = [
  { menu: '数据源管理', heading: '数据源管理' },
  { menu: '数据清洗', heading: '数据清洗' },
  { menu: '质量评估', heading: '质量评估' },
  { menu: '知识库', heading: '知识库' },
  { menu: '报告中心', heading: '报告中心' },
]

test('侧边栏 5 个业务页可切换，标题、激活态与二级面包屑正确', async ({ page }) => {
  await loginViaUi(page)

  for (const item of PAGES) {
    const link = page.getByRole('navigation', { name: '主菜单' }).getByRole('link', {
      name: item.menu,
    })
    await link.click()

    await expect(page.getByRole('heading', { name: item.heading })).toBeVisible()
    await expect(link).toHaveAttribute('aria-current', 'page')
    await expect(page.getByRole('navigation', { name: '面包屑' })).toHaveCount(0)
  }

  // 二级页面应显示父级返回面包屑
  await page
    .getByRole('navigation', { name: '主菜单' })
    .getByRole('link', { name: '清洗结果与人工筛选' })
    .click()
  await expect(page.getByRole('heading', { name: '清洗结果与人工筛选' })).toBeVisible()
  await expect(page.getByRole('navigation', { name: '面包屑' })).toContainText('数据清洗')
  await expect(page.getByRole('navigation', { name: '面包屑' })).toContainText('清洗结果与人工筛选')

  // 回到 Dashboard：面包屑应隐藏，侧边栏高亮切回数据概览
  const dashboardLink = page.getByRole('navigation', { name: '主菜单' }).getByRole('link', {
    name: '数据概览',
  })
  await dashboardLink.click()
  await expect(page.getByRole('heading', { name: '数据概览' })).toBeVisible()
  await expect(dashboardLink).toHaveAttribute('aria-current', 'page')
  await expect(page.getByRole('navigation', { name: '面包屑' })).toHaveCount(0)
})
