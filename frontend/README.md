# AI Insight Hub - 前端

基于 **React 18 + Vite 5 + TailwindCSS 3 + Radix UI + TanStack React Query v5** 构建的前端工作台。

## 技术栈

- **框架与构建**：React 18 · Vite 5 · React Router v6（`src/router.jsx` 懒加载路由）
- **状态与请求**：TanStack React Query v5（服务端状态）· Zustand 4（`auth` / `datasource`）· Axios
- **UI 与图表**：TailwindCSS 3 · Radix UI · Recharts · `react-hot-toast` · `react-markdown`
- **测试与规范**：Vitest + Testing Library · Playwright E2E · ESLint · Prettier

## 页面与导航工作流

左侧导航按工作流分为 4 组（见 `src/components/layout/Sidebar.jsx` 与 `src/router.jsx`）：

1. **数据概览**：`/dashboard`
2. **考题准备**：`/data-sources`（数据源）· `/data-cleaning`（数据清洗）· `/qa-datasets`（QA 数据集与版本/标签）
3. **RAG 体检与优化**：`/rag-evaluations`（批量评测与 Target 管理）· `/rag-evaluations/playground`（单题调试与调参重跑）· `/rag-evaluations/compare`（基线对比）· `/observability`（Agent 链路追踪）· `/reports`（评估报告）
4. **历史业务质检与系统**：`/quality-assessment` · `/insights` · `/knowledge-base`（内置示范）· `/audit-logs` · `/settings`

## 本地开发与验证

```bash
cd frontend
cp .env.example .env
npm install
npm run dev                # http://localhost:5173（/api 自动代理到 localhost:8000）
```

常用检查命令：

```bash
npm run lint               # ESLint（--max-warnings 0）
npm run test:coverage      # Vitest 单测与覆盖率门禁
npm run build              # 生产构建
npm run test:e2e           # Playwright E2E（需前后端服务已启动）
```
