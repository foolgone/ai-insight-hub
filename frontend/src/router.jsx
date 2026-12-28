import { Suspense, lazy } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { ProtectedRoute } from './components/auth/ProtectedRoute'
import { PublicOnlyRoute } from './components/auth/PublicOnlyRoute'
import { PageLoading } from './components/common/PageLoading'

const AppLayout = lazy(() =>
  import('./components/layout/AppLayout').then(mod => ({ default: mod.AppLayout }))
)
import {
  AuditLogs,
  AuthCallback,
  Dashboard,
  DataCleaning,
  CleanedReview,
  DataSources,
  ForgotPassword,
  Insights,
  KnowledgeBase,
  Login,
  NotFound,
  Observability,
  QualityAssessment,
  QualityAssessmentDetail,
  QaDatasets,
  RagEvaluationCaseDetail,
  RagEvaluationCompare,
  RagEvaluationDetail,
  RagEvaluationPlayground,
  RagEvaluations,
  Register,
  Reports,
  Settings,
} from './lib/routeComponents'

/** 路由表（D-F06 / §7.1）：8 个业务路由 + 404。 */
export function AppRoutes() {
  return (
    <Suspense fallback={<PageLoading fullscreen label="正在加载工作台..." />}>
      <Routes>
        <Route element={<PublicOnlyRoute />}>
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route path="/forgot-password" element={<ForgotPassword />} />
        </Route>
        <Route path="/auth/callback" element={<AuthCallback />} />
        <Route element={<ProtectedRoute />}>
          <Route element={<AppLayout />}>
            <Route index element={<Navigate to="/dashboard" replace />} />
            <Route path="dashboard" element={<Dashboard />} />
            <Route path="data-sources" element={<DataSources />} />
            <Route path="data-cleaning" element={<DataCleaning />} />
            <Route path="data-cleaning/review" element={<CleanedReview />} />
            <Route path="quality-assessment" element={<QualityAssessment />} />
            <Route path="quality-assessment/:id" element={<QualityAssessmentDetail />} />
            <Route path="insights" element={<Insights />} />
            <Route path="qa-datasets" element={<QaDatasets />} />
            <Route path="rag-evaluations" element={<RagEvaluations />} />
            <Route path="rag-evaluations/playground" element={<RagEvaluationPlayground />} />
            <Route path="rag-evaluations/compare" element={<RagEvaluationCompare />} />
            <Route path="rag-evaluations/:runId" element={<RagEvaluationDetail />} />
            <Route
              path="rag-evaluations/:runId/cases/:itemId"
              element={<RagEvaluationCaseDetail />}
            />
            <Route path="knowledge-base" element={<KnowledgeBase />} />
            <Route path="observability" element={<Observability />} />
            <Route path="reports" element={<Reports />} />
            <Route path="audit-logs" element={<AuditLogs />} />
            <Route path="settings" element={<Settings />} />
          </Route>
        </Route>
        <Route path="*" element={<NotFound />} />
      </Routes>
    </Suspense>
  )
}
