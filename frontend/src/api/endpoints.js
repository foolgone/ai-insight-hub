/**
 * API 路径常量（A-1：业务代码禁止散落字符串）。
 * 所有路径均相对于 baseURL `/api/v1`。
 */
export const API_PREFIX = '/api/v1'

export const endpoints = {
  auth: {
    login: '/auth/login',
    refresh: '/auth/refresh',
    logout: '/auth/logout',
    register: '/auth/register',
    emailCodes: '/auth/email-codes',
    passwordReset: '/auth/password/reset',
    passwordSet: '/auth/password/set',
    oauthProviders: '/auth/oauth/providers',
    oauthAuthorize: provider => `/auth/oauth/${provider}/authorize`,
    oauthBindUrl: provider => `/auth/oauth/${provider}/bind-url`,
    oauthExchange: '/auth/oauth/exchange',
    identities: '/auth/identities',
    identityByProvider: provider => `/auth/identities/${provider}`,
  },
  dashboard: {
    summary: '/dashboard/summary',
  },
  users: {
    me: '/users/me',
    password: '/users/me/password',
    llmCredential: '/users/me/llm-credential',
    llmCredentialVerify: '/users/me/llm-credential/verify',
    asrCredential: '/users/me/asr-credential',
  },
  apiKeys: {
    root: '/api-keys',
    byId: keyId => `/api-keys/${keyId}`,
  },
  datasources: {
    root: '/datasources',
    byId: id => `/datasources/${id}`,
    upload: id => `/datasources/${id}/upload`,
    clean: id => `/datasources/${id}/clean`,
    columns: id => `/datasources/${id}/columns`,
    cleanedData: id => `/datasources/${id}/cleaned-data`,
    cleanedDataExport: id => `/datasources/${id}/cleaned-data/export`,
    cleanedDataReviewSummary: id => `/datasources/${id}/cleaned-data/review-summary`,
    cleanedDataBatchReview: id => `/datasources/${id}/cleaned-data/batch-review`,
    cleanedDataBatchReviewByFilter: id => `/datasources/${id}/cleaned-data/batch-review-by-filter`,
    cleanedDataById: (id, dataId) => `/datasources/${id}/cleaned-data/${dataId}`,
    rawData: id => `/datasources/${id}/raw-data`,
    rawDataStructure: (id, rawId) => `/datasources/${id}/raw-data/${rawId}/structure`,
  },
  datasourceTypes: {
    root: '/datasource-types',
    byId: id => `/datasource-types/${id}`,
  },
  analysis: {
    quality: id => `/datasources/${id}/analyze/quality`,
    qualityResults: id => `/datasources/${id}/analysis/quality`,
    qualityReview: (id, resultId) => `/datasources/${id}/analysis/quality/${resultId}/review`,
    // 批次（一次评估任务）与批次对比
    qualityRuns: id => `/datasources/${id}/runs`,
    qualityRunCompare: (id, baseRunId, targetRunId) =>
      `/datasources/${id}/runs/${baseRunId}/compare/${targetRunId}`,
    insightRunCompare: (id, baseRunId, targetRunId) =>
      `/datasources/${id}/runs/${baseRunId}/insight-compare/${targetRunId}`,
    qualityIssues: id => `/datasources/${id}/analysis/quality/issues`,
    insights: id => `/datasources/${id}/analyze/insights`,
    insightsResults: id => `/datasources/${id}/analysis/insights`,
    summaries: id => `/datasources/${id}/analysis/summaries`,
  },
  knowledge: {
    extract: id => `/datasources/${id}/extract-knowledge`,
    faq: id => `/datasources/${id}/knowledge/faq`,
    faqById: (id, faqId) => `/datasources/${id}/knowledge/faq/${faqId}`,
    search: id => `/datasources/${id}/knowledge/search`,
    gaps: id => `/datasources/${id}/knowledge/gaps`,
    gapById: (id, gapId) => `/datasources/${id}/knowledge/gaps/${gapId}`,
    coverage: id => `/datasources/${id}/knowledge/coverage`,
  },
  reports: {
    byDatasource: id => `/datasources/${id}/reports`,
    byId: reportId => `/reports/${reportId}`,
    download: reportId => `/reports/${reportId}/download`,
  },
  ragEvaluations: {
    root: '/rag/evaluations',
    trends: '/rag/evaluations/trends',
    calibration: '/rag/evaluations/calibration',
    playground: '/rag/evaluations/playground',
    importTraces: '/rag/evaluations/import-traces',
    compare: '/rag/evaluations/compare',
    byId: runId => `/rag/evaluations/${runId}`,
    results: runId => `/rag/evaluations/${runId}/results`,
    failures: runId => `/rag/evaluations/${runId}/failures`,
    reviews: runId => `/rag/evaluations/${runId}/reviews`,
    caseReview: (runId, itemId) => `/rag/evaluations/${runId}/cases/${itemId}/review`,
    promoteGap: (runId, itemId) => `/rag/evaluations/${runId}/cases/${itemId}/promote-gap`,
    remediationPlan: runId => `/rag/evaluations/${runId}/remediation-plan`,
    rerunBadcases: runId => `/rag/evaluations/${runId}/rerun-badcases`,
    retry: runId => `/rag/evaluations/${runId}/retry`,
    cancel: runId => `/rag/evaluations/${runId}/cancel`,
  },
  ragTargets: {
    root: '/rag/targets',
    presets: '/rag/targets/presets',
    testDraft: '/rag/targets/test-draft',
    byId: id => `/rag/targets/${id}`,
    test: id => `/rag/targets/${id}/test`,
  },
  rag: {
    trace: traceId => `/rag/traces/${traceId}`,
  },
  qaDatasets: {
    root: '/qa-datasets',
    byId: datasetId => `/qa-datasets/${datasetId}`,
    versions: datasetId => `/qa-datasets/${datasetId}/versions`,
    version: (datasetId, versionId) => `/qa-datasets/${datasetId}/versions/${versionId}`,
    versionPreflight: (datasetId, versionId) =>
      `/qa-datasets/${datasetId}/versions/${versionId}/preflight`,
    importItems: (datasetId, versionId) => `/qa-datasets/${datasetId}/versions/${versionId}/import`,
    publish: (datasetId, versionId) => `/qa-datasets/${datasetId}/versions/${versionId}/publish`,
    archive: (datasetId, versionId) => `/qa-datasets/${datasetId}/versions/${versionId}/archive`,
    generateDraft: (datasetId, versionId) =>
      `/qa-datasets/${datasetId}/versions/${versionId}/generate-draft`,
    items: (datasetId, versionId) => `/qa-datasets/${datasetId}/versions/${versionId}/items`,
    item: (datasetId, versionId, itemId) =>
      `/qa-datasets/${datasetId}/versions/${versionId}/items/${itemId}`,
    stats: datasetId => `/qa-datasets/${datasetId}/stats`,
  },
  tasks: {
    list: '/tasks',
    stream: '/tasks/stream',
    byId: taskId => `/tasks/${taskId}`,
    cancel: taskId => `/tasks/${taskId}/cancel`,
    retry: taskId => `/tasks/${taskId}/retry`,
  },
  cost: {
    summary: '/cost/summary',
  },
  auditLogs: {
    list: '/audit-logs',
  },
  observability: {
    overview: '/observability/overview',
    traces: '/observability/traces',
    traceDetail: traceId => `/observability/traces/${traceId}`,
    promoteDatasetItem: traceId => `/observability/traces/${traceId}/promote-dataset-item`,
  },
  copilot: {
    config: '/copilot/config',
    session: (scopeType, scopeId) => `/copilot/sessions/${scopeType}/${scopeId}`,
    messages: (scopeType, scopeId) => `/copilot/sessions/${scopeType}/${scopeId}/messages`,
    confirmAction: actionId => `/copilot/actions/${actionId}/confirm`,
    cancelAction: actionId => `/copilot/actions/${actionId}/cancel`,
  },
  demo: {
    seed: '/demo/seed',
    reset: '/demo/reset',
  },
}
