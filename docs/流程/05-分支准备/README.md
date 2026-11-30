# 05 分支准备

**定位**：为本次任务涉及的每个仓库准备隔离工作树，锁定基线提交，保证后续编码不碰用户原有改动。

**账本阶段**：`<端>.branch_check`（旧单为 `branch_check`）。

**执行角色**：主会话发起，宿主 Git 入口执行，Agent 只读核对。

## 前置

- 计划已登记本端配置键，任务与仓库映射齐全。
- 当前配置与领取快照仍授权同一批仓库和分支。

## 怎么做

1. 主会话领取本阶段，保存 `attempt_id`、分段和绝对截止时间。
2. 调用 `record branch_prepare`，一次覆盖本端全部目标仓库；`application` / `service` 只用于核对配置键。
3. 宿主仅在目标 ref 本地不存在时，非交互抓取 `origin` 的精确分支，然后按账本固定路径创建工单工作树。
4. 主会话当场读回 `repositories`，再用 `branch_inspect` 只读核对实际提交；整体提交到 `attempt_finish.evidence.repositories`。
5. 中断时用原事件和相同数据读回，或 `host_git_status` 按 `operation_id` 查询，不要另起操作。

**禁止**：Agent 自行 `fetch`、`worktree add`、`commit`、`checkout`、`merge`、`rebase`、`cherry-pick`，或用 `HUSKY=0`、`--no-verify` 跳过 hooks。

## 可改点

| 想改什么 | 改哪里 | 注意 |
| --- | --- | --- |
| 前端/后端工作区位置 | `workspaces.frontend`、`workspaces.backend` | 路径相对 `.agents/` 解析 |
| 应用或服务的仓库与目标分支 | `development.frontend_bundle.applications.<键>`、`development.backend_bundle.services.<键>` 的 `repository`、`branch` | 改分支前确认远端存在、拾取快照一致 |
| 哪些仓库允许写 | `runtime.worker_git_write_repositories` | 普通仓库须同时包含对应 `frontend:<键>` 或 `backend:<键>`；删除即撤销 |
| 后端子模块分支 | `srv-workspace/submodule-branch.txt` 与该仓 `AGENTS.md` | 不得用 `.gitmodules` 或当前 checkout 推断 |
| 前端子应用分支组合 | `aggregation-platform-4/AGENTS.md` 的分支表与 `scripts/repo.js` | 当前配置统一 `AI-development`；与其仓库规则冲突时先核对再动手，并记录依据 |
| 工作树命名与位置 | 宿主实现 `git_broker.py` | 改这里会影响所有工单，优先不动 |

## 证据

- `repositories`：逐仓工作树绝对路径、基线提交、目标分支。
- `branch_inspect` 的只读核对结果。
- 部分失败时已完成仓库的回执保留，失败仓库记录原因。

## 失败

| 回执 | 处置 |
| --- | --- |
| `host_git_failed` | 保留成功仓库，按原因修复后新事件重试失败仓库 |
| `host_git_busy` / `host_git_stop_unverified` | 先对账原进程和日志，确认停止再继续 |
| 目标 ref 缺失 | 只抓 `origin` 精确分支；不要推断远端无分支 |
| 同步会覆盖未提交改动 | 停止并报告，不得覆盖用户改动 |

## 延伸

- 协议：[branches.md](../../../.agents/skills/zentao-autodelivery/references/branches.md#准备工作树)
- 账本命令：[workflow-cli.md](../../../.agents/skills/zentao-autodelivery/references/workflow-cli.md#受控开发-git-请求)
- 下一阶段：[06 编码与候选提交](../06-编码与候选提交/README.md)
- 阶段索引：[流程 README](../README.md)
