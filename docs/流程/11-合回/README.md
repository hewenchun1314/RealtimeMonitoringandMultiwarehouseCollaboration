# 11 合回

**定位**：把通过审查与验收的候选提交合回目标分支，并核对合回后的树与实际交付内容一致。

**账本阶段**：`<端>.integration`。

**执行角色**：主会话发起，宿主 Git 入口执行。

## 前置

- 本端验收通过，候选 `versions` 有效。
- 目标分支与工作树归属已核验。

## 怎么做

1. 主会话调用 `record integration_merge`，等待宿主逐仓回执。
2. 宿主针对已包含、可快进、历史分叉分别处理；需要协调本地改动时先保存快照、执行 hooks、恢复两层改动再核验。
3. 单仓冲突时，在当前阶段组织逐文件解决，以新 `event_id` 重提 `resolutions`：`conflict_id`、覆盖全部冲突路径的 `files`、非空 `verification`。
4. 成功回执登记 `versions` 与逐仓 `merged_versions`；最终树与候选不同时补 `merged_verification` 和任务复验。
5. 启用合回后 E2E 的前端路线，用实际合回 SHA 做页面验收。

Agent 不得自行 `merge`、`rebase` 或强推；冲突解决只提交文件内容与依据。

## 可改点

| 想改什么 | 改哪里 | 注意 |
| --- | --- | --- |
| 合到哪个分支 | `applications.<键>.branch`、`services.<键>.branch` | 与分支准备的目标分支保持一致 |
| 冲突解决策略 | 本文件「怎么做」与 [branches.md](../../../.agents/skills/zentao-autodelivery/references/branches.md#合回与恢复) | 无法判断意图时记录双方内容，不强行取一侧 |
| 用户本地改动的处理 | 宿主实现，见 `branches.md` | 必须保留 staged/unstaged 两层，不允许 `reset --hard` |
| 本阶段时限 | `development.step_timeout_minutes.integration`（当前 45 分钟） | 超时保留现场并记录 |
| 合回后是否重跑页面验收 | `e2e.after_integration` | 与 [10 前端页面验收](../10-前端页面验收/README.md) 联动 |

## 证据

- 逐仓候选 SHA 与 `merged_versions`。
- 冲突解决清单与核对依据（功能语义、验证方式）。
- 最终树变化时的 `merged_verification`。

## 失败

| 回执 | 处置 |
| --- | --- |
| `integration_conflict` | 在当前阶段解决后新事件重提，逐层处理新冲突 |
| `integration_retest_required` | 核对实际 SHA、用户改动恢复和 hooks，重跑受影响验证后确认 |
| `integration_retry_required` | 原工作区已恢复，新事件续接合回 |
| 部分仓库失败 | 保留成功仓库回执，失败仓库单独处理 |
| 未完成的暂存区或工作区恢复 | 该仓继续由原工单占用，不得另起操作 |

## 延伸

- 协议：[branches.md](../../../.agents/skills/zentao-autodelivery/references/branches.md#合回与恢复)
- 账本命令：[workflow-cli.md](../../../.agents/skills/zentao-autodelivery/references/workflow-cli.md#受控开发-git-请求)
- 下一阶段：[12 推送与发布](../12-推送与发布/README.md)
- 阶段索引：[流程 README](../README.md)
