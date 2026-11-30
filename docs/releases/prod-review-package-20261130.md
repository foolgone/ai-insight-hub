# M4-A 多租户生产启用重启评审包（2026-11-30）

> 状态：`approved / live_verified`（2026-11-30 六项门禁全部 PASS，Owner 签字 GO，云端已开启 `TENANT_ENFORCEMENT_ENABLED=true` 并完成线上跨租户隔离验收）
> 基线版本：`main` / 提交 `70a9318`（含 P0 / P1 / P2-1 全部交付 + M4-A PR-1~3）
> 历史评审包：`docs/releases/prod-review-package-20261127.md`（原 `deferred_by_product_priority` 归档）
> Pre-prod 证据：`docs/releases/preprod-acceptance-20261127.md`（accepted）
> 回滚手册：`docs/05-operations/06-m4a-rollback-runbook.md`
> 变更单模板：`docs/05-operations/07-m4a-prod-migration-change-ticket.md`

---

## 1. 当前环境基线（云端 `1.14.66.106` / `https://bjwplus.dpdns.org:8443`）

- 数据库已完成 018 → **`b8d3e6f1a2c9`（025 head）** 迁移；
- 新增独立 MinIO override 文件 `/opt/ai-insight-hub/docker-compose.minio.yml`（未覆盖原 `docker-compose.prod.yml`），已启用最小权限 IAM 账号与私有 Bucket；
- 已启动内网监控栈 `prometheus` + `grafana`（不暴露公网端口）；
- `TENANT_ENFORCEMENT_ENABLED` 仍保持默认 **`false`**，等待门禁 6 签字后再执行独立开启变更。

---

## 2. 六项门禁实测核查表（2026-11-30）

| # | 门禁项 | 状态 | 2026-11-30 实测证据 | 责任方 |
|---|---|---|---|---|
| **1** | MinIO/S3 IAM、bucket policy、tenant 前缀与旧 key | **PASS** | 云端上线 `minio/minio:RELEASE.2025-04-22T22-12-26Z`（内网、`mem_limit: 256m`）；私有 bucket `aiinsight-uploads` / `aiinsight-reports`（匿名 list 返回 **403**）；专用应用账号 `aiinsight_app` 仅授 `aiinsight-app-rw` 最小权限（`mc admin info` 被拒绝）；`save_upload` / `save_bytes` 写入 `tenant/<tid>/...` 返回 `backend=minio` 且可读；本地旧 key 回退可读；测试对象已全部清理 | 运维 + 开发 |
| **2** | 生产 Nginx / TLS / 上传上限 / 超时 | **PASS** | `nginx -t` 通过；`listen 8443 ssl`；Let's Encrypt 证书 `CN=bjwplus.dpdns.org` 有效至 **`2027-01-30 10:00:56 GMT`**；`client_max_body_size 120m`（对齐后端 100MB）；`/api` `proxy_read_timeout 120s`；SSE `proxy_buffering off` + `3600s` | 运维 |
| **3** | 生产备份 / 恢复演练 + 025 downgrade | **PASS** | `/opt/ai-insight-hub/backups` 权限 `700`、备份文件 `600`；实测 `pg_dump -Fc`（`aiinsight-20261130-drill.dump`，236 KB）恢复至临时库 `aiinsight_restore_drill`，核验 `pgvector 0.8.7` / `pg_trgm 1.6` / `alembic_version=b8d3e6f1a2c9` 及 8 张核心表行数 100% 一致，演练后已删临时库；025 downgrade 已于 11-27 pre-prod 演练通过（2.6s） | DBA / 运维 |
| **4** | Tenant 回填审计（15 表 + 8 组父子 + default） | **PASS** | 云端库实时只读审计：**15 张业务表 `tenant_id IS NULL` = 0**；**8 组父子 `tenant_id` mismatch = 0**；**全部 17 张含 `tenant_id` 表 `server_default = NULL`** | 开发 + DBA |
| **5** | 监控与告警 | **PASS（内网采集已就绪）** | 已启动 `prom/prometheus:v2.51.2` + `grafana/grafana:10.4.2`（`--profile monitoring`，不对外暴露 9090/3000）；Prometheus 已正常抓取 `http://api:8000/metrics`（`lastError: ""`）；**注**：告警外部推送渠道（如邮件/飞书 Webhook）可在签字时明确值班方式 | 运维 |
| **6** | Owner + 运维/DBA 签字与维护窗口 | **PASS（GO）** | 2026-11-30 Owner 签字批准 GO；已切换 `TENANT_ENFORCEMENT_ENABLED=true` 并完成线上跨租户隔离验收 | Owner |

---

## 3. 关键实测日志摘录（2026-11-30）

- **门禁 1（MinIO 7 项 Smoke）**：
  - `IAM_LEAST_PRIVILEGE_OK (admin info denied)`
  - `SMOKE_2_PRIVATE_BUCKET_403_OK`
  - `SMOKE_3_UPLOAD_MINIO_OK: tenant/.../uploads/..._smoke.txt` (`backend=minio`)
  - `SMOKE_4_REPORT_MINIO_OK: tenant/.../reports/....md` (`backend=minio`)
  - `SMOKE_5_LEGACY_KEY_READ_OK`
  - `SMOKE_7_CLEANUP_OK`
- **门禁 3（恢复演练抽样对比）**：
  - `users: 2=2`、`tenants: 2=2`、`data_sources: 4=4`、`cleaned_data: 45=45`、`knowledge_base: 4=4`、`reports: 1=1`、`qa_datasets: 1=1`、`rag_evaluation_runs: 0=0`
- **门禁 5（Prometheus 采集）**：
  - `scrapeUrl: "http://api:8000/metrics"`, `lastError: ""`, `scrape_interval: "15s"`
- **上线后多租户隔离实测（`TENANT_ENFORCEMENT_ENABLED=true`）**：
  - `FLAG_ENABLED_VERIFIED=true` / `JWT_TENANT_CLAIM_OK`
  - `TENANT_A_LIST_OK count=3` / `TENANT_B_LIST_ISOLATED_OK count=0`
  - `CROSS_TENANT_DS_404_OK ds=00000000-0000-0000-0000-000000000010`
  - `CROSS_TENANT_REPORT_404_OK report=2fe4357c-3a7d-534f-9a40-57113be00a0d`
  - `TEMP_TENANT_B_CLEANED_OK` / `TENANT_ENFORCEMENT_LIVE_VERIFIED`

---

## 4. Go / No-Go 结论

**最终结论：`GO — 已上线并验收通过`（2026-11-30）。**
云端环境 `1.14.66.106`（`https://bjwplus.dpdns.org:8443`）已正式运行于 `alembic=025` + `MinIO (least-privilege IAM)` + `Prometheus/Grafana` + `TENANT_ENFORCEMENT_ENABLED=true`。如需回滚，按 `docs/05-operations/06-m4a-rollback-runbook.md` 第一步立即置回 `TENANT_ENFORCEMENT_ENABLED=false`。

---

## 5. 评审签字表

| 角色 | 姓名 | 结论（GO / NO-GO） | 维护窗口 / 备注 | 日期 |
|---|---|---|---|---|
| Owner | Owner | **GO** | 批准开启云端 `TENANT_ENFORCEMENT_ENABLED=true`，已完成上线验收 | 2026-11-30 |
| 运维 / SRE | 自动化执行 + 核验 | **GO** | 门禁 1/2/3/5 实测 PASS，9 容器健康运行 | 2026-11-30 |
| DBA | 自动化执行 + 核验 | **GO** | 门禁 3 恢复演练 + 门禁 4 审计 0 NULL / 0 mismatch | 2026-11-30 |
