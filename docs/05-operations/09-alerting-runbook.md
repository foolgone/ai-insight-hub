# M4-A 告警规则与值班处置手册（Runbook）

> 对应规则文件：`monitoring/prometheus/alerts.yml`  
> 对应路由模板：`monitoring/alertmanager/alertmanager.yml`  
> 策略要求：新告警先跑 **2 周观察期**（发至 `feishu-observation`），确认无频繁误报后再升至 `feishu-oncall`。

---

## 告警总览

| 告警名 | 级别 | 责任人 | 触发条件 | 观察期建议 |
|---|---|---|---|---|
| `AiInsightApiDown` | `critical` | `platform-ops` | `up{job="aiinsight-api"} == 0` 持续 1m | 立即启用 |
| `AiInsightLlmErrorRateHigh` | `warning` | `ai-platform` | 5m LLM 失败率 > 15%（样本 ≥ 5） | 2 周观察 |
| `AiInsightLlmLatencyP95High` | `warning` | `ai-platform` | 5m LLM P95 延迟 > 30s 持续 10m | 2 周观察 |
| `AiInsightAgentFailureSpike` | `warning` | `ai-platform` | 10m 单 Agent 失败率 > 20%（样本 ≥ 5） | 2 周观察 |
| `AiInsightDailyCostRateSpike` | `warning` | `finops` | 1h 进程观测成本增量 > 20 | 2 周观察 |

---

## 逐项处置步骤

### 1. `AiInsightApiDown`
1. `docker ps` 检查 `aiinsight-prod-api-1` 与 `aiinsight-prod-nginx-1` 状态；
2. `docker logs --tail 100 aiinsight-prod-api-1` 排查 OOM / DB 连接 / 启动报错；
3. 重启 `api` 后必须 `restart nginx` 刷新上游 IP 缓存，验证 `/api/v1/health` 返回 200。

### 2. `AiInsightLlmErrorRateHigh`
1. 查 `llm_calls` 表最近 15 分钟 `status='failed'` 的 `error_type` / `error_message`；
2. 区分平台 Key（`key_source='server'`）与用户 BYOK（`key_source='user'`）；
3. 若为上游 429/5xx，确认限流退避是否生效，必要时切换备用模型或降级。

### 3. `AiInsightLlmLatencyP95High`
1. 在 Grafana 对比 `llm_latency_seconds` 与并发任务数；
2. 检查是否为长音频转写或批量 RAG 评测集中触发，按需调小 worker 并发。

### 4. `AiInsightAgentFailureSpike`
1. 按 `$labels.agent` 定位具体模块（cleaning / evaluation / extraction / insight / rag_judge）；
2. 抽查失败任务日志与 Prompt/Schema 校验错误；若为 RAG Judge 偶发格式错误，核对是否为已知模型限制。

### 5. `AiInsightDailyCostRateSpike`
1. **对账口径**：Prometheus 仅作进程内趋势信号，最终费用以 `GET /api/v1/cost/summary`（`llm_calls` 表）为准；
2. 排查是否存在循环重试任务或异常大批量导入；必要时在环境变量调低 `TENANT_MONTHLY_COST_LIMIT` 触发 graceful stop（拒绝新任务入队，不硬杀运行中任务）。
