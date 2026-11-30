# 03 拆分

**定位**：把材料拆成可交付的研发任务，确定走纯前端、纯后端还是跨端，定下接口约定和每项验收条件。

**账本阶段**：`split`。

**执行角色**：拆分 Agent；主会话负责派发和核对。

## 前置

- `material_check` 已通过，材料标记和正文已保存在账本。
- Story 已通过正式评审且需求为激活状态。

## 怎么做

1. 确定研发路线：材料里有明确的前端/后端标记就用标记；没有标记时按项目允许的路线、代码现状和验收条件研判。
2. 在 `.local/zentao-delivery-v2/items/<marker>/round-<n>/split.md` 写拆分说明：路线、任务边界、依赖、逐项验收条件。
3. 提交结构化任务：`evidence.tasks.frontend`、`evidence.tasks.backend`，每项含 `id`、`description`、`acceptance`，可选 `depends_on`；需要页面与后端联合验收的后端任务加 `"joint_acceptance": true`。
4. 跨端工单补 `interface_contract`，并给出 `ai_scope` 和 `rationale`。
5. 满足不了的验收条件写入 `blockers`；只阻止交接的条目另列 `handoff_blockers`。
6. 需要确认现有能力、应用归属或跨应用依赖时，查公司 MCP `company-knowledge`，在 `split.md` 记录引用与结论。

任务编号整单唯一，后端任务先执行。账本证据与同轮 `split.md` 必须一致。

## 可改点

| 想改什么 | 改哪里 | 注意 |
| --- | --- | --- |
| 允许哪些研发路线 | `development.allowed_requirement_types` | 当前三条全开；只验证一条时可收窄 |
| 拆分粒度和编号规则 | 本文件「怎么做」 | 跨修订保留原编号，新增独立要求另用新编号 |
| 任务字段格式 | [workflow-cli.md](../../../.agents/skills/zentao-autodelivery/references/workflow-cli.md#拆分证据示例) | 账本按字段校验，改字段先改协议 |
| 阻断与交接阻断的口径 | 本文件 + [stages.md](../../../.agents/skills/zentao-autodelivery/references/stages.md#新领取的工单) | `blockers` 默认全部阻止交接 |
| 知识库查询时机和范围 | 本文件 + [公司知识库查询](../../../.agents/skills/zentao-autodelivery/references/stages.md#公司知识库查询) | 只查与当前任务相关的最少信息 |
| 禅道子任务同步 | 项目配置的流程设置与 Task 同步器 | 本项目配置未显式开启，默认不同步 |

## 证据

- `split.md` 路径与内容。
- `tasks` 清单、`ai_scope`、`rationale`、`interface_contract`、`blockers`、`handoff_blockers`。
- 知识库引用：`itemId`、`versionId`、发布状态及其影响的拆分决定。

## 失败

| 情况 | 处置 |
| --- | --- |
| 双端配置但材料标记矛盾 | 记录歧义与依据，不要强行二选一 |
| 没有可实施任务但存在无法满足的验收条件 | 提交空任务清单并列明 `blockers` |
| 设计与计划阶段发现接口约定要改 | 以 `repair_required: true` + `contract_changed: true` 回到本阶段修订 |
| 拆分修订 | 提交完整的新任务清单、接口约定和修改原因，轮次递增 |

## 延伸

- 协议：[stages.md](../../../.agents/skills/zentao-autodelivery/references/stages.md#新领取的工单)
- 账本命令：[workflow-cli.md](../../../.agents/skills/zentao-autodelivery/references/workflow-cli.md#拆分证据示例)
- 下一阶段：[04 设计与计划](../04-设计与计划/README.md)
- 阶段索引：[流程 README](../README.md)
