# P1 后端评审：QA 数据集归档与删除策略

> 状态：`approved`（2026-11-30 owner 评审通过，进入实施）
> 关联范围：`docs/releases/product-p0-scope-20261127.md` 第 3 节（P1）
> 数据库迁移：**无（0 migration，保持 Alembic head 025 不变）**
> 生产影响：不触碰生产库、不新增表/列、不修改现有外键约束

---

## 1. 背景与目标

Phase 1 构建 QA 数据集（`qa_datasets` / `qa_dataset_versions` / `qa_dataset_items`）时，为避免误删不可逆，暂未开放数据集/版本删除与归档接口，仅在数据模型中预留了 `qa_dataset_versions.status = 'archived'`。

随着 P0-A `/qa-datasets` 管理页上线及高频演示/试用，用户产生大量测试数据集和废稿版本，需要提供安全、可追溯的生命周期收口能力：
1. 允许清理**未被评测引用**的误建数据集与草稿版本；
2. 对**已被 RAG 评测引用**的已发布版本，禁止硬删除，改为**版本归档（`published → archived`）**，保障历史评测可复现与审计链完整。

---

## 2. 现有数据模型与外键约束核查

基于当前代码事实核查：

| 项 | 现状事实 | 代码位置 |
|---|---|---|
| 版本状态约束 | `CHECK (status IN ('draft', 'published', 'archived'))` 已存在 | `backend/app/models/qa_dataset.py:87-90` |
| 级联关系（数据集内部） | `qa_dataset_versions.dataset_id` 与 `qa_dataset_items.version_id` 均为 `ON DELETE CASCADE` | `backend/app/models/qa_dataset.py:105, 145` |
| 评测 Run 引用约束 | `rag_evaluation_runs.dataset_version_id` 为 `ON DELETE RESTRICT` | `backend/app/models/rag_evaluation.py:90` |
| 评测结果引用约束 | `rag_evaluation_results.dataset_item_id` 为 `ON DELETE RESTRICT` | `backend/app/models/rag_evaluation.py:178` |
| 评测 Run 数据集列 | `rag_evaluation_runs.dataset_id` 为 `ON DELETE SET NULL` | `backend/app/models/rag_evaluation.py:85` |
| RAG Trace 引用 | `rag_traces.dataset_item_id` 为 `ON DELETE SET NULL` | `backend/app/models/rag.py:73` |
| 发起评测状态守门 | `create_run` 强制校验 `if version.status != "published":` | `backend/app/services/rag_evaluation_service.py:213` |

**核心结论**：
- 数据库层面已通过 `ON DELETE RESTRICT` 保证「被引用的版本与条目不可删除」，且 `archived` 状态已预留、评测创建已拦截非 `published` 版本；
- 因此本方案**无需新增任何 Alembic migration**，纯应用层（repository + service + api + frontend）即可安全闭环。

---

## 3. 状态机与接口设计

### 3.1 版本状态机

```text
draft ──(publish)──▶ published ──(archive)──▶ archived
  │
  └──(delete，仅无 Run 引用时)──▶ [已删除]
```

- `draft`：可编辑/导入/删除条目，可发布，可删除草稿版本；**不可直接归档**（草稿无历史评测价值）。
- `published`：条目不可变，可用于新建 RAG 评测，**不可单独删除**，可归档为 `archived`。
- `archived`：只读历史保留，**不可再新建 RAG 评测**，不可重新发布，不可单独删除；仍可作为 `create_version(from_version_id=...)` 的 copy-on-write 源或历史评测追溯依据。
- **边界说明 1（归档版本与历史 Run 的 `retry_run`）**：`rag_evaluation_service.retry_run` 沿用父 Run 快照且仅校验 checksum，不限制 `version.status == "published"`；因此版本归档后**禁止新建 Run，但预期允许对历史失败 Run 执行重试补跑**，不改动现有 `retry_run` 逻辑。
- **边界说明 2（未被引用的 `published`/`archived` 版本随数据集整体删除）**：单独调用 `DELETE /{dataset_id}/versions/{version_id}` 对 `published`/`archived` 一律返回 409（维持版本不可变语义）；但当整个数据集下**所有版本均未被任何评测 Run/结果引用**时，允许 `DELETE /{dataset_id}` 204 级联删除该数据集及其下属版本与条目，以支持清理误建或测试用数据集。

### 3.2 新增 API 端点（挂载于 `/api/v1/qa-datasets`）

| 方法与路径 | 成功状态码 | 响应体 | 允许条件 | 拒绝条件（409 `QA_DATASET_IMMUTABLE`） |
|---|---|---|---|---|
| `POST /{dataset_id}/versions/{version_id}/archive` | `200 OK` | `QaDatasetVersionRead` | `version.status == "published"` | `version.status == "draft"`（提示草稿请直接修改或删除）或 `version.status == "archived"`（提示版本已归档） |
| `DELETE /{dataset_id}/versions/{version_id}` | `204 No Content` | 无 | `version.status == "draft"` 且无关联 `rag_evaluation_runs` | `version.status != "draft"`（已发布/已归档版本不可删除）或存在评测 Run 引用 |
| `DELETE /{dataset_id}` | `204 No Content` | 无 | 该数据集下所有版本均无关联 `rag_evaluation_runs`（且无关联 `rag_evaluation_results`） | 任一版本存在评测 Run/结果引用（提示「数据集已被评测记录引用，请改用版本归档」） |

> **错误码复用**：复用现有领域异常 `QaDatasetImmutableError`（HTTP 409，`code = "QA_DATASET_IMMUTABLE"`），不新增错误码，保持 `test_errors.py` 38 个错误码契约稳定。

---

## 4. 权限、多租户与分层约束

| 维度 | 约束 |
|---|---|
| **RBAC 权限** | 三个端点均使用 `Depends(require_roles(*WRITE_ROLES))`（`platform_admin` / `tenant_admin` / `user` 可操作，`viewer` 返回 403） |
| **归属与多租户** | Service 层沿用 `tenant_scope` + `assert_owner(user, dataset.user_id)`；跨租户或越权统一按现有规范返回 404/403 |
| **分层契约** | 所有查询引用计数与 `session.delete` 均收口至 `app/repositories/qa_dataset.py`；`app/api/` 禁止直接操作 ORM/session；符合 5 条 `import-linter` 契约 |
| **并发安全** | Service 先做引用存在性检查给出友好 409；若极端并发下撞 DB `IntegrityError`（外键 RESTRICT），捕获后**立即抛出 `QaDatasetImmutableError`**，不得在同一 session 上继续执行任何查询（交由 `get_db` 统一 rollback），绝不吐 500 |

---

## 5. 前端联动范围（评审通过后同步实现）

仅改动 `frontend/src/api/qaDatasets.js`、`frontend/src/api/endpoints.js` 与 `frontend/src/pages/QaDatasets/index.jsx`：
1. **`published` 版本**：操作区新增「归档版本」按钮（`Popconfirm` 二次确认：说明「归档后不可再发起新评测，历史评测记录保留」）。
2. **`draft` 版本**：操作区新增「删除草稿」按钮（`Popconfirm` 二次确认：说明「将永久删除该草稿版本及其全部条目」）。
3. **数据集标题区**：新增「删除数据集」按钮（`Popconfirm` 二次确认）。
   - **选中态联动**：删除当前选中数据集成功后，必须同步执行 `setSelectedId(null)`（并重置 `selectedVersionId` / `itemPage`）再失效 `qaDatasetKeys.all` 缓存，避免 `detailQuery` 继续请求已删 ID 报 404，并让现有 `useEffect` 自动切换到剩余列表首个数据集。
4. **409 细分错误展示（必改）**：`frontend/src/lib/errorMessages.js` 中 `MESSAGES['QA_DATASET_IMMUTABLE']` 固定映射为「已发布的数据集版本不可修改，请创建新版本」，直接调用 `getErrorMessage(err)` 会覆盖后端细分提示。这三个操作的错误处理统一优先判断 `err?.code === 'QA_DATASET_IMMUTABLE' && err?.message ? err.message : getErrorMessage(err)`，确保准确呈现「数据集已被评测记录引用，请改用版本归档」等具体原因。
5. **只读角色**：`viewer` 隐藏上述全部按钮。

---

## 6. 测试与验收清单

- [x] 后端单测 / 集成测试：
  - `published` → `archive` 成功，归档后无法新建 RAG 评测，历史 Run 详情/对比仍正常；
  - `draft` / `archived` 调 `archive` 返回 409；
  - `draft` 版本删除成功（204）；`published` / `archived` 版本删除返回 409；
  - 未被引用的数据集删除成功（204，级联清理版本与条目）；被评测 Run 引用的数据集删除返回 409；
  - `viewer` 调用返回 403；跨租户调用返回 404。
- [x] `test_openapi.py` 登记新增路径；`black` / `flake8` / `mypy` / `lint-imports` 全绿。
- [x] 前端 `QaDatasets.test.jsx` 覆盖归档版本、删除草稿、删除数据集（含清空当前选中态并切到剩余首项不报 404）、409 后端细分提示不被默认文案覆盖与 `viewer` 隐藏；`npm run lint` / `npm run build` 通过。

---

## 7. 风险与回滚

- **风险**：硬删除未被引用的数据集/草稿版本不可逆；前端通过 `Popconfirm` 二次确认降低误操作概率。
- **回滚**：无 DB migration，代码回滚（`git revert`）即可完全恢复，无数据 schema 遗留。

---

## 8. 评审结论（待签字）

| 评审项 | 结论 | 备注 |
|---|---|---|
| 零 migration 方案可行性 | 已通过 | 复用既有 `archived` 状态与 `ON DELETE RESTRICT` |
| 归档 / 删除策略边界 | 已通过 | 被引用禁删、引导归档；未引用允许硬删 |
| 错误码与权限设计 | 已通过 | 复用 `QA_DATASET_IMMUTABLE` (409) 与 `WRITE_ROLES`；前端优先展示 409 细分文案 |
| **最终决策** | **`approved`** | 2026-11-30 Owner 签收通过 |
