import { lazy } from 'react'

/**
 * 懒加载 + 可预加载：路由 chunk 在空闲时提前拉取，切换栏目不再等网络。
 * 独立成文件是为了让 `router.jsx` 只导出组件（react-refresh 要求）。
 */
export function lazyWithPreload(factory) {
  const Component = lazy(factory)
  Component.preload = factory
  return Component
}

export const Login = lazyWithPreload(() => import('../pages/Login'))
export const Register = lazyWithPreload(() => import('../pages/Register'))
export const ForgotPassword = lazyWithPreload(() => import('../pages/ForgotPassword'))
export const AuthCallback = lazyWithPreload(() => import('../pages/AuthCallback'))
export const Settings = lazyWithPreload(() => import('../pages/Settings'))
export const Dashboard = lazyWithPreload(() => import('../pages/Dashboard'))
export const DataSources = lazyWithPreload(() => import('../pages/DataSources'))
export const DataCleaning = lazyWithPreload(() => import('../pages/DataCleaning'))
export const CleanedReview = lazyWithPreload(() => import('../pages/CleanedReview'))
export const QualityAssessment = lazyWithPreload(() => import('../pages/QualityAssessment'))
export const QualityAssessmentDetail = lazyWithPreload(
  () => import('../pages/QualityAssessment/Detail')
)
export const Insights = lazyWithPreload(() => import('../pages/Insights'))
export const QaDatasets = lazyWithPreload(() => import('../pages/QaDatasets'))
export const RagEvaluations = lazyWithPreload(() => import('../pages/RagEvaluations'))
export const RagEvaluationDetail = lazyWithPreload(() => import('../pages/RagEvaluations/Detail'))
export const RagEvaluationCaseDetail = lazyWithPreload(
  () => import('../pages/RagEvaluations/CaseDetail')
)
export const RagEvaluationCompare = lazyWithPreload(() => import('../pages/RagEvaluations/Compare'))
export const RagEvaluationPlayground = lazyWithPreload(
  () => import('../pages/RagEvaluations/Playground')
)
export const Observability = lazyWithPreload(() => import('../pages/Observability'))
export const KnowledgeBase = lazyWithPreload(() => import('../pages/KnowledgeBase'))
export const Reports = lazyWithPreload(() => import('../pages/Reports'))
export const AuditLogs = lazyWithPreload(() => import('../pages/AuditLogs'))
export const NotFound = lazyWithPreload(() => import('../pages/NotFound'))

const ROUTE_BY_PATH = {
  '/dashboard': Dashboard,
  '/data-sources': DataSources,
  '/data-cleaning': DataCleaning,
  '/data-cleaning/review': CleanedReview,
  '/quality-assessment': QualityAssessment,
  '/insights': Insights,
  '/qa-datasets': QaDatasets,
  '/rag-evaluations': RagEvaluations,
  '/rag-evaluations/playground': RagEvaluationPlayground,
  '/rag-evaluations/compare': RagEvaluationCompare,
  '/observability': Observability,
  '/knowledge-base': KnowledgeBase,
  '/reports': Reports,
  '/audit-logs': AuditLogs,
  '/settings': Settings,
}

const PRELOADED = new Set()

/** 按需悬停/聚焦预取单个路由 chunk，替代空闲全量 19 路由并发预取。 */
export function preloadRouteByPath(path) {
  const component = ROUTE_BY_PATH[path]
  if (!component || PRELOADED.has(path)) return
  PRELOADED.add(path)
  component.preload().catch(() => {
    PRELOADED.delete(path)
  })
}
