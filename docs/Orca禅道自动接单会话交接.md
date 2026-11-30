# Orca 禅道自动接单会话交接

海能发地质工程一体化项目 · 2026 年 11 月 29 日

## 接手时先读

本次工作从评估 Orca 能否承接现有禅道无人值守交付开始，经过 Windows 上的工作树、Playwright 和跨对话排队验证，最终整理成七 Bot 的落地方案。当前交付是方案和隔离验证证据。**正式七 Bot 组、监测器到 Orca 的长期派发适配和双端并行账本仍待实施。**

- **项目工作区** `E:/RealtimeMonitoringandMultiwarehouseCollaboration`，Windows，实际 shell 为 PowerShell。
- **主方案** [Orca 禅道自动接单落地方案](Orca禅道自动接单落地方案.md)。
- **会话 ID** `01a226e9-20f2-78d1-b94d-355c2a21ba22`。
- **原始 session 文件** [当前会话 JSONL](C:/Users/35346/.codex/sessions/2026/11/29/rollout-2026-11-29T18-45-42-01a226e9-20f2-78d1-b94d-355c2a21ba22.jsonl)。文件首条 `session_meta` 的 ID 和工作区已与当前会话核对。
- **用户边界** 现有 `miya`、`architect`、`engineer`、`reviewer-astra` 四个 Bot 只作只读参考。正式七 Bot 单独创建、单独配置。用户已结束共享队列的额外实验，并明确可使用 worktree。

## 前因与方案取舍

现有禅道流程由 `monitor.py` 扫描、核对资格、去重、领取和排队。SQLite 账本绑定工单、会话和阶段，后续由宿主办理材料同步、Git、独立测试、发布、原 Story 或 Bug 的备注及附件回写。用户希望借 Orca 把岗位和协作组织出来，保留目前已经可用的交付链。 [现有入口](../README.md) · [工单执行技能](../.agents/skills/zentao-autodelivery/SKILL.md)

最终方案新增独立的七个角色，沿用现有项目配置和执行器。每张禅道单绑定一个主 Bot 对话。主 Bot 派工与协调，阶段推进依据账本中的有效尝试和宿主回执。七份可直接使用的 `SOUL.md`、交接字段和实施顺序均已收入主方案。

| 新 Bot | 职责 |
| --- | --- |
| `zentao-monitor` | 可由 Orca 定时触发同一监测脚本或汇报已领取的新单及异常。领取与正式派发走现有监测器和账本。 |
| `zentao-lead` | 按原工单对话调度，核对回执，处理返工、受阻、恢复和收尾。 |
| `zentao-review` | 核对 Story 需求仓库材料或 Bug 原单复现，确定范围和验收条件。 |
| `zentao-architect` | 出技术方案、接口契约和两端依赖，标记真实联调用例及需要决策的问题。 |
| `zentao-dev` | 对同一单按端派 worker，在宿主核验的工单 worktree 开发、构建和跑单测。 |
| `zentao-test` | 独立审查、接口验收、Playwright E2E 及复测，记录实际版本与逐项结果。 |
| `zentao-release` | 调用现有宿主发布入口，核对制品、目标、运行版本和部署后结果。 |

**“先跑串行”的澄清。** 这指试点先挑一张单，沿现有阶段顺序跑通 Orca 派发、绑定、执行、恢复和回写。监测器依旧可以扫描和入队多张单。最终方案要求同一张跨端单的前后端能同时开发。

**当前定时入口。** 已启用的 Codex 桌面任务「海能发｜禅道需求自动接单」每小时调用一次 `monitor.py --once`。Orca 可以独立配置等效的定时触发。先在隔离配置和账本验证 Orca 执行提供方及恢复，同一正式范围切换后使用一个定时入口。 [现有接单指令](禅道定时接单指令.md) · [定时切换方案](Orca禅道自动接单落地方案.md#定时触发与监测脚本)

## 配置、选仓与材料评审

仓库映射统一使用 [.agents/zentao-project.json](../.agents/zentao-project.json#L14)。`ZENTAO_DELIVERY_CONFIG` 可以覆盖默认文件。路径以实际配置文件所在目录为基准解析，新单领取时保存快照，宿主执行时同时核对当前授权。Orca 各 Bot 使用同一配置和账本。

| 用途 | 当前本机目录 | 配置 |
| --- | --- | --- |
| Story 需求材料 | `req-demo` | `workspaces.requirement`，本机 `welllog/dev` 跟踪 `origin/welllog/dev` |
| 前端代码 | `aggregation-platform-4` | `workspaces.frontend`，具体仓库键、相对路径和目标分支由 `development.frontend_bundle.applications` 提供 |
| 后端服务 | `srv-workspace` | `workspaces.backend`，具体服务由 `development.backend_bundle.services` 提供 |
| 后端按需依赖 | `tet-datapool` | `backend_dependencies.datapool` 单独配置路径、访问模式和交付分支 |

Story 领取前按配置核对 Git 上游和读取权限。评审阶段主 Bot 通过宿主申请 `material_sync`，拿到分支、上游和 SHA，再按禅道原单定位 `requirements/<材料目录>/intent.md`，读取它引用的规格、原型、接口与验收材料。账本核对路径和已同步的提交。区分需求仓库暂时不可用与同步成功后确认材料缺失。Bug 主要读取原单描述、复现和附件。 [现有材料评审规则](../.agents/skills/zentao-autodelivery/references/stages.md#需求材料同步与本地评审)

普通 Story 和常规 Bug 的开发计划通过 `applications`、`services`、`task_repositories` 选择配置中的仓库键。快速 Bug 由 `material_check` 登记 `repositories`。宿主从工单快照解析目标，核对当前仓库和写权限，给出实际 worktree 与基线 SHA。Orca worker 使用该回执的绝对路径。 [选仓代码](../.agents/skills/zentao-autodelivery/scripts/branch_check.py#L25) · [Git 工作树与合回](../.agents/skills/zentao-autodelivery/references/branches.md)

## 并行开发、联调与账本改造

跨端单经材料评审和架构确认后，主 Bot 按同一版契约同时派前端与后端。前端用模拟响应做页面和独立测试，后端同时完成服务与接口测试。共享文件由一个负责人写入，合回、浏览器端口和发布继续受资源锁控制。

当前本机前端 E2E 默认走测试网关，网关与 `smart-geo` 的 `internalrd-test` 发布目标一致。**默认联调路径是后端候选发布到已配置的测试环境，读回运行版本，再用本单的本地前端或宿主启动的前端运行真实 E2E。** 对未配置测试发布的服务，可在依赖齐全时用本单隔离的本地后端和临时代理。该路径还需补受控启动时限、路由和运行版本取证。合回后 E2E 按实际前端 SHA 执行，联合回执同时记录真实请求路由、契约版本和后端运行版本。 [联调方案](Orca禅道自动接单落地方案.md#联调和证据) · [前端网关配置](../.agents/zentao-project.json#L240)

现行跨端步骤先后端再交接、最后前端。`work_items.stage` 只有一个当前阶段，`attempts.single_attempt` 也只允许整单一个活动尝试。要实现双端并行，需要在领取快照版本化路线，在账本分别记录公共、前端、后端阶段和活动尝试，并按显式依赖放行联调。单端重试保留另一端的有效尝试，整单重拆时按影响范围处理证据。同步调整按整单单阶段读取的 Git、材料同步、部署、E2E、恢复、看板和收尾调用。旧单按原快照继续。 [现有账本](../.agents/skills/zentao-autodelivery/scripts/ledger.py#L33) · [现有跨端顺序](../.agents/skills/zentao-autodelivery/scripts/delivery_scope.py#L27) · [方案里的账本迁移](Orca禅道自动接单落地方案.md#五现有账本改造)

## 本会话已经验证的事项

| 验证 | 实际结果 | 证据与覆盖范围 |
| --- | --- | --- |
| Windows Orca 1.4.280 复用 Git 入口生成的工单 worktree | `engineer` 的测试对话派出 Codex worker，派发 `ctx_84a0580bc87d`。初始目录、Git 根目录、分支、HEAD 和相对探针匹配，Git 仍只列原检出和工单 worktree。 | 使用真实宿主 `branch_prepare` 和临时仓。仅验证只读执行及复用。工作树夹具已清理，细节可从原始 session 查阅。 |
| Orca worker 直接跑现有 Playwright | `reviewer-astra` 的测试对话派出 `ctx_4ee08ef033cb`。模拟 Bug `HNF-2f7b01ad2f12359e1f4a` 的两条浏览器用例通过，合回、浏览器和账本 SHA 一致。旧 SHA 登记返回 `evidence_required`。Windows 受控进程已停止。 | 真实 Chrome 和 Playwright 1.60.0，测试页面和账本为隔离夹具。 [原始 Playwright 回执](C:/Users/35346/AppData/Local/Temp/zentao-orca-e2e-evidence-3e87b41c/playwright.json) · [版本与账本核对](C:/Users/35346/AppData/Local/Temp/zentao-orca-e2e-evidence-3e87b41c/version-check.json) |
| 双对话同时修改同一处 | 独立测试 Bot `zentao-queue-probe` 的两条聊天同时发送，SQLite 队列使后项实际等待约 4.6 秒。最终返回 `Reviewed Map (ready)`，两项改动均保留。 | 普通临时目录，未建 Git worktree。覆盖已知冲突目标后的串行写入。 [队列证据](C:/Users/35346/AppData/Local/Temp/orca-queue-probe-4bf0c120/queue-verification.json) |
| Orca 派单身份 | 普通 Codex 会话发命令出现 `no_active_sender_terminal`。改用专用的 Orca 本机终端，能发到指定 Bot 并创建所需对话。 | 已验证本机一轮派单。后台常驻、启动恢复、断线对账和同一业务工单的自动续接仍待验证。 |

早期试跑发生在用户明确保护现有四个 Bot 之前。`engineer` 和 `reviewer-astra` 各收到一条独立测试聊天。已确认 `reviewer-astra` 的 `SOUL.md`、`bot.json`、`MEMORY.md` 在试跑中未修改，Orca 自动在其日志里新增了已完成测试事项 `#3`。随后队列试验只使用新测试 Bot。其本地目录仍存在，本次 `orca bot list` 未列出它。交接时保留这些历史记录供核对。

## 接手后按什么顺序推进

1. **先看用户下一步授权。** 本会话完成了方案、实测和交接文档。当前没有要求修改现有四个 Bot、启用正式接单、发布服务、回写禅道或提交推送。
2. **首个实现目标是独立环境里的串行派单及恢复。** 用一个稳定派单编号消费账本待办，先初始化新主 Bot 对话，收到可核验的绑定回执后才开工。响应丢失时查原对话和操作。验证 Orca 暂时关闭、发送终端身份失效、恢复后仍只有一个有效绑定。以现有宿主受控入口验证实际写权限，区分 Orca 对话 ID、派发 ID 和 Codex 线程 ID。
3. **再做双端账本。** 增加端别活动尝试和依赖，迁移时替换旧全单唯一索引并同步改用具体尝试读取。用明确的跨端工单验证两端编码时间重叠、单端重试保留另一端结果，以及旧回执被拒绝。
4. **最后核对真实业务联调、发布和回写。** 用测试目标验证实际前端资源与真实后端路由、版本匹配。把独立通过、真实联合通过、失败或受阻分开记录。按测试 Story 和 Bug 读回实际备注及附件。
5. **保留现有工作区改动。** 会话交接时主方案仍是新增未跟踪文件，原工作区还存在已修改的 `docs/禅道需求bugAI自动话流程.md` 和未跟踪目录 `srv-workspace/`、`tet-datapool/`、`undefined/`。接手前先核对 Git 状态，按仓库指引沿已有证据排查。

实施前入口包括 [项目 AGENTS.md](../AGENTS.md)、[工单账本命令](../.agents/skills/zentao-autodelivery/references/workflow-cli.md)、[前端 E2E](../.agents/skills/zentao-autodelivery/references/e2e.md) 和 [后端服务验收](../.agents/skills/zentao-autodelivery/references/backend.md)。
