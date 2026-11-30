# 02 材料核对

**定位**：确认这一单要做什么、材料在哪、能不能开工。Story 先同步需求仓库再核对，Bug 直接核对复现与范围。

**账本阶段**：`material_check`（Story 另有 `material_sync` 状态查询）。

**执行角色**：主会话；Story 可派评审 Agent，Bug 简化接单时由主会话直接做。

## 前置

- 工单已绑定会话并 `start`。
- 需求仓库 `workspaces.requirement` 存在且跟踪上游（只读预检通过）。

## 怎么做

### Story

1. 调用 `record material_sync` 同步需求仓库，回执含核验后的 `branch`、`upstream`、`commit`。
2. 在同步后的提交上读材料，通常是 `requirements/<目录>/intent.md`。
3. 提交 `evidence.path`，例如 `requirements/ZT-123/intent.md`，相对需求工作区。
4. 需要正式评审时由评审执行器提交禅道评审并读回；评审通过且需求激活后才进入拆分。
5. 文件确实缺失时提交 `outcome: "failed"` 和 `evidence.material_file_status: "missing"`，账本跳过重试，结论为「待补材料」。

### Bug

1. 从原单提取复现步骤、预期结果、实际结果、页面或接口。
2. 提交 `evidence.detail`（复现与结果）、`evidence.repositories`（`{"frontend":["应用键"]}` 或 `{"backend":["服务键"]}`）、`evidence.acceptance`（可复验条件数组）。
3. 跨端补 `evidence.interface_contract`，并声明 `depends_on_backend`。
4. 无法确认材料或目标仓库时按实际阻断登记，不要猜。

## 可改点

| 想改什么 | 改哪里 | 注意 |
| --- | --- | --- |
| 评审前是否同步需求仓库 | `runtime.sync_requirement_before_review` | 关掉后材料以本地当前分支为准 |
| Bug 是否走简化接单 | `runtime.streamlined_bug_intake` | 开：跳过评审、拆分、设计与计划；关：走完整路线 |
| 材料目录规范 | 本文件「怎么做」+ 需求仓库约定 | 改规范要同步通知需求方，原单写法见 [前端E2E操作手册](../../前端E2E操作手册.md) |
| 本阶段时限 | `development.step_timeout_minutes.material_check`（当前 10 分钟） | 时限是单次尝试上限 |
| 正式评审实现 | `scripts/story_review_sync.py` | 改流程先改文档，再改脚本 |
| 材料同步实现 | `scripts/material_sync.py` | 同步失败按链路错误处理，不用本地文件替代 |

## 证据

- Story：`path`、`material_sync` 回执的 `branch`/`upstream`/`commit`、材料摘要。
- Bug：`detail`、`repositories`、`acceptance`、必要的 `interface_contract`。
- 缺材料：`material_file_status: "missing"` 与核对依据。

## 失败

| 情况 | 处置 |
| --- | --- |
| 需求文件缺失 | `failed` + `missing`，结论「待补材料」，回写原单 |
| 评审待确认或需求未激活 | 释放研发名额，等对账，条件满足后沿原会话续接 |
| 评审版本、轮次或账号变化 | 重新评审，不能沿用旧结论 |
| Bug 关键信息缺失 | 记录缺项和受影响范围，按「待补材料」收尾 |

## 延伸

- 协议：[stages.md](../../../.agents/skills/zentao-autodelivery/references/stages.md#需求材料同步与本地评审)、[Bug 接单核对](../../../.agents/skills/zentao-autodelivery/references/stages.md#bug-接单核对)
- 账本命令：[workflow-cli.md](../../../.agents/skills/zentao-autodelivery/references/workflow-cli.md#record-阶段执行和写回)
- 原单怎么写：[前端E2E操作手册.md](../../前端E2E操作手册.md)
- 阶段索引：[流程 README](../README.md)
