# 14 异常与恢复

**定位**：超时、重试、受控停止、任务级阻断和续跑的统一规则。各阶段文档只写本阶段特有失败，共性处理以本文件为准。

**覆盖范围**：所有阶段。

## 时限与重试

- 每个时限都是**单次尝试**的最长耗时，从实际开始起算，提前完成立即推进。
- 时限取自 `development.step_timeout_minutes`；未配置的阶段用默认值。
- 失败最多重试 `development.max_retries_per_step` 次（当前 3 次）；重启沿用原尝试、原次数和原会话。
- 超时必须登记 `outcome: "timed_out"`、`stop_confirmed: true` 和非空 `stop_evidence`。

## 分类处理

| 类型 | 判定 | 动作 |
| --- | --- | --- |
| 代码问题 | 候选版本上的业务断言失败、编译错误、审查发现缺陷 | `repair_required: true`，回对应端 coding |
| 环境问题 | 依赖下载失败、端口占用、数据库不可达、服务未起 | 修环境后重试原验证，不改代码 |
| 材料问题 | 需求文件缺失、关键信息不足 | `failed` + 依据，结论「待补材料」 |
| 执行问题 | 超时、进程归属不明 | 先确认停止与隔离，再决定重试或阻断 |

## 受控停止

1. 开始尝试前确认能按时限停止执行，并登记本次启动的进程归属（PID、启动时间、所属尝试）。
2. 到截止时间停止本次执行，只结束归属于本次尝试的进程，保留用户原有服务。
3. 确认停止或有效隔离后才能重试或释放名额；未证实的保留名额继续对账。
4. 用户明确要求停跑时用 `record stop`，证据须含 `chat_status: "idle"` 和 `owned_processes_active_after_stop: 0`；停跑的单不自动恢复。

Agent 中断回执、shell 会话退出和进程树退出是三份不同证据，不能互相替代。

## 任务级阻断

- 已拆分工单的部分任务受阻时，在 `attempt_finish.evidence.task_blockers` 按任务编号到原因登记，例如 `{"B5": "归档接口缺少全井原子写入契约，证据见 backend/design.md"}`。
- 同阶段其余任务完成且证据覆盖可执行范围时，可提交成功。
- 阻断与已有结果一并保存，后续阶段继续执行无依赖任务。

## 恢复

| 场景 | 做法 |
| --- | --- |
| 进程中断、结果不明 | 先用原事件或 `host_git_status` 读回，不另起操作 |
| Git 操作中断 | 按宿主日志与工作区身份恢复，确认停止后再续 |
| 阶段失败但可重试 | `retry` 续跑本步，沿用原尝试与截止时间 |
| 已阻断且有恢复条件 | `record recover`，`recovery_id` 与 `evidence` 对应同一恢复证据，从首个仍失败的步骤继续 |
| 评审后 `intent.md` 变化 | 从 `material_check` 重新开始，再按新材料拆分 |

## 可改点

| 想改什么 | 改哪里 | 注意 |
| --- | --- | --- |
| 各阶段时限 | `development.step_timeout_minutes.*` | 键名含点号的写在 JSON 字符串里，如 `"backend.deploy"` |
| 重试次数 | `development.max_retries_per_step` | 当前 3 次 |
| 结论口径 | [13 收尾与回写](../13-收尾与回写/README.md#结论) | 阻断与待验证不要混用 |
| 阶段进程监管 | `scripts/stage_runner.py` | 改这里影响所有阶段，先改文档再改实现 |
| 阻断原因格式 | 本文件「任务级阻断」 | 原因要可定位，附证据路径 |

## 证据

- 每次尝试的进程回执与标准输出：`<证据目录>/<attempt_id>/<phase>/`。
- 停止证据：Agent 状态、进程退出或有效隔离的核验结果。
- 阻断：`task_blockers`、`blockers.md`。

## 延伸

- 协议：[stages.md](../../../.agents/skills/zentao-autodelivery/references/stages.md#超时和受控停止)
- 账本动作：[workflow-cli.md](../../../.agents/skills/zentao-autodelivery/references/workflow-cli.md#工单动作)
- 阶段运行器：[stage-runner.md](../../../.agents/skills/zentao-autodelivery/references/stage-runner.md)
- 阶段索引：[流程 README](../README.md)
