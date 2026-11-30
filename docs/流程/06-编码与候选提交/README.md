# 06 编码与候选提交

**定位**：开发 Agent 在已核验的工作树里完成代码改动、构建和自测，主会话通过统一 Git 入口提交为候选版本。

**账本阶段**：`<端>.coding`（返工时可能是 `repair_coding` 等分段）。

**执行角色**：本端开发 Agent 编辑，主会话提交。

## 前置

- 本端工作树已核验，`repositories` 已登记。
- 设计和计划已提交，接口约定已确认。

## 怎么做

1. 开发 Agent 只在本次工单工作树内编辑，不改用户原有改动，不切换分支。
2. 后端用配置的构建命令产出可运行包，前端按应用仓库脚本构建；构建和自测结果留证。
3. 开发 Agent 返回逐仓：改动前 `expected_head`、字面相对路径 `files`、`message`、`verification`（实际命令与观测结果）。
4. 主会话调用 `record candidate_commit`，按仓库键批量提交，等待宿主回执。
5. 宿主按仓库 hooks 提交并读回 SHA；主会话把成功的 `versions` 登记为候选。

`files` 只接受字面相对路径，可登记删除文件；不接受通配符、目录、越界路径、Git 元数据和宿主命令。只能在 coding 分段提交。

## 可改点

| 想改什么 | 改哪里 | 注意 |
| --- | --- | --- |
| 后端构建命令 | `development.backend_bundle.services.<服务键>.build_command` | 数组形式；改完只对之后领取的工单生效，在跑的单沿用领取快照 |
| 前端构建方式 | 应用仓库 `package.json` 脚本与 `scripts/` | 与目标分支现有脚本保持一致 |
| 构建缓存目录 | `runtime.worker_cache_paths` | 当前 `~/.m2/repository`；换构建工具时同步 |
| 提交信息规范 | 各仓 `AGENTS.md` 与提交约定 | 前端基座用约定式提交，见其 `AGENTS.md`「提交信息规范」 |
| 候选文件清单约束 | [workflow-cli.md](../../../.agents/skills/zentao-autodelivery/references/workflow-cli.md#受控开发-git-请求) | 放宽清单等于放宽审查边界，不建议 |
| 本阶段时限 | `development.step_timeout_minutes.coding`（当前 120 分钟） | 超时先确认进程停止再登记 |

## 证据

- `versions`：仓库键到候选提交 SHA。
- 每仓 `verification`：构建命令、退出结果、必要产物路径。
- 后端跨端工单的联调文档草稿（正式交接在 `handoff`）。

## 失败

| 回执 | 处置 |
| --- | --- |
| `host_git_failed` | 保留成功仓库，按失败原因和诊断目录处理失败仓库 |
| `candidate_retest_required` | hooks 改写候选或提交后检查失败：核对既有 SHA，重跑受影响检查，用新事件确认 |
| `host_git_rejected` / `host_git_inactive` | 绑定、阶段、截止时间或授权失效，不要强推重试 |
| 单测发现要改代码 | 由单测阶段发 `repair_required: true` 回到本阶段，生成新的候选版本 |

新候选会让旧版本的审查、验收证据失效，下游必须按新 SHA 重跑。

## 延伸

- 协议：[branches.md](../../../.agents/skills/zentao-autodelivery/references/branches.md#编码与候选提交)
- 下一阶段：[07 单元测试](../07-单元测试/README.md)
- 阶段索引：[流程 README](../README.md)
