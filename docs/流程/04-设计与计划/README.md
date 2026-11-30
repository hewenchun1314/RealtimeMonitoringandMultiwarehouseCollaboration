# 04 设计与计划

**定位**：本端开发 Agent 说明怎么改、改哪些文件、分几步做，让后续编码和审查有可核对的依据。

**账本阶段**：`<端>.design`、`<端>.plan`（旧单可能为 `design` / `plan`）。

**执行角色**：本端开发 Agent；主会话核对产物。

## 前置

- `split` 已通过，任务清单和接口约定已登记。
- 本端任务范围已由账本确定（纯前端只读前端入口，纯后端只读后端入口）。

## 怎么做

1. 在 `.local/zentao-delivery-v2/items/<marker>/round-<n>/frontend/` 或 `backend/` 写 `design.md`：方案、涉及文件和位置、接口与数据变化、兼容性、风险、验证方式。
2. 同目录写 `plan.md`：按拆分任务编号列出实施步骤、每步改动仓库和验证方式。
3. 提交计划证据时登记配置键：前端 `evidence.applications`，后端 `evidence.services`，数组非空且不重复。
4. 任务与仓库的对应关系写 `task_repositories`，例如 `{"F1":["app"],"F2":["app","shell"]}`，覆盖每项实际涉及的全部仓库。
5. 设计引用知识库时，先读 `split.md` 的引用；需要补共享组件、接口或上游依赖证据时再查原文，并在 `design.md` 记录结论和核验位置。

## 可改点

| 想改什么 | 改哪里 | 注意 |
| --- | --- | --- |
| 设计文档必写内容 | 本文件「怎么做」 | 改要求后历史工单不追溯，新单生效 |
| 计划粒度 | 本文件「怎么做」 | 步骤要能对应到任务编号，便于验收逐项核对 |
| 本阶段时限 | `development.step_timeout_minutes.design`、`.plan`（当前各 45 分钟） | 单次尝试上限，超时按 [14 异常与恢复](../14-异常与恢复/README.md) 处理 |
| 需要引用的上游依赖 | `backend_dependencies` 配置与读取权限 | 只读依赖供查阅，可写依赖才列入计划 |
| 知识库查询方式 | [公司知识库查询](../../../.agents/skills/zentao-autodelivery/references/stages.md#公司知识库查询) | API Key 由 `KNOWLEDGE_HUB_API_KEY` 提供 |

## 证据

- `design.md`、`plan.md` 的实际路径。
- 计划回执中的 `applications` / `services` / `task_repositories`。
- 设计里引用的文件、接口和知识库条目。

## 失败

| 情况 | 处置 |
| --- | --- |
| 设计发现接口约定或任务划分要改 | `repair_required: true` + `contract_changed: true`，回到 `split` |
| 计划缺少非空且唯一的配置键 | 补齐后重提，不要用空数组占位 |
| 关键输入缺失 | 写明所缺内容和本地证据，按阻断登记 |

## 延伸

- 协议：[stages.md](../../../.agents/skills/zentao-autodelivery/references/stages.md#新领取的工单)
- 后端设计与联调文档要求：[backend.md](../../../.agents/skills/zentao-autodelivery/references/backend.md)
- 下一阶段：[05 分支准备](../05-分支准备/README.md)
- 阶段索引：[流程 README](../README.md)
