---
name: zentao-dev-task-flow
description: 人工盯着执行单条禅道研发任务：接入、环境准备、可行性、计划审批、开始、验收、收尾交付，所有禅道写操作先出计划再经用户确认。
---

# 禅道研发任务执行（人工确认制）

管理**已存在的禅道研发任务**的完整生命周期。脚本入口：`python .agents/skills/zentao-dev-task-flow/scripts/zentao_dev_task.py <命令>`。

## 为什么保留这个技能

本工作区同时存在 `zentao-autodelivery`（无人值守接单），两者分工不同，不能互相替代：

- `zentao-autodelivery` 面向**后台自动派单**，监测进程自己领单、自己写回，执行 Agent 被明确禁止向人提问或等待确认（见其 `scripts/worker.py` 的提示词）。适合批量、低风险、可回滚的单子。
- 本技能面向**有人在场盯着的单子**：需要人在每一步看计划、拍板、验收。典型场景是关键需求、跨系统改造、要给客户交付物、或用户要求全程可见的任务。
- 本技能的写操作粒度更细：创建前置任务、开始任务、完成收尾都能单独执行并单独确认，而无人值守链路是整单自动推进到底。

因此本技能保留，作为"人工确认"通道；`zentao-autodelivery` 作为"无人值守"通道。同一张工单只能走其中一条，不要交叉占用。

## 硬规则：写操作先计划、再确认

所有会写入禅道的动作（`prereq` 创建前置任务、`start` 同步任务状态、`finish` 上传附件/写备注/完成任务/指派回）都必须两段式执行：

1. 先执行 `--dry-run`，把生成的计划完整展示给用户：要写哪个任务、改什么状态、附件清单、备注内容、指派给谁。
2. 用户明确同意后，再加 `--confirm` 真正执行。

脚本自身会校验显式确认：写操作不带 `--confirm` 时直接以退出码 2 拒绝、不写禅道；`--dry-run` 与 `--confirm` 互斥。脚本只能验证 `--confirm` 是否存在，**无法验证计划是否真的给人看过** —— 这一步由执行方保证，不要跳过。

不写禅道的命令（`init`、`prepare`、`feasibility`、`plan`、`status`、`config-show`）不受此限，但 `init --force` 重置本地状态机同样要求 `--confirm`。

`approve-plan --confirm` 是开发启动的唯一门槛：用户批准 `dev-plan.md` 后才能 `start`。

## 状态机

严格线性，不允许跳步：

```
initialized → prepared → feasibility_done → plan_done → plan_approved → developing → accepted → finished
```

`status` 随时可查当前阶段、禅道任务实际状态和建议的下一步命令。

## 命令

| 命令 | 作用 | 是否写禅道 |
| --- | --- | --- |
| `init` | 接入任务，创建本地工作区与 context | 否（只读） |
| `prepare` | 收集并校验仓库、分支、构建/测试命令、运行时 | 否 |
| `prereq` | 创建前置任务并指派协同人员 | 是（dry-run → `--confirm`） |
| `feasibility` | 记录可行性结论与阻塞项 | 否 |
| `plan` | 记录开发计划 `dev-plan.md` | 否 |
| `approve-plan` | 用户批准开发计划 | 否（本地门槛，需 `--confirm`） |
| `start` | 开始开发，任务 wait → doing | 是 |
| `accept` | 记录用户验收结论 | 否 |
| `finish` | zip 附件 + 备注 + 完成任务 + 指派回 | 是（dry-run → `--confirm`） |
| `status` | 查看阶段、禅道状态、下一步 | 否 |
| `config-show` / `config-forget` | 查看或删除本机已保存配置 | 否（本地） |

常用流程：

```text
python zentao_dev_task.py init --task-id <id> --username <账号> --password-stdin
python zentao_dev_task.py prepare --repo-path <仓库> --branch <分支>
python zentao_dev_task.py feasibility --report-file feasibility.md --conclusion feasible
python zentao_dev_task.py plan --plan-file dev-plan.md
python zentao_dev_task.py approve-plan --confirm
python zentao_dev_task.py start
python zentao_dev_task.py accept --pass --evidence-file acceptance-evidence.md
python zentao_dev_task.py finish --dry-run
python zentao_dev_task.py finish --confirm --reuse
```

## 凭据

- 密码只从 `--password-stdin` 或环境变量 `ZENTAO_PASSWORD` 读取，不写进命令历史。
- 本机配置默认在 `~/.dev-skills/zentao-dev-task-flow/zentao.json`，Windows 用 DPAPI 保存密码。
- 密码、token 不打印、不写入 `context.json`、zip 和仓库。
- `--reuse` 会复用上次保存的地址、账号和任务，使用前必须先向用户确认。

## 工作区与产物

本地工作区 `.zentao-dev-task/<task-id>/`，含 `context.json`（原子写，不含密码/token）与 `documents`、`attachments` 子目录。收尾时的 zip 附件、验收证据、可行性报告都从这里取。

## 退出码

| 码 | 含义 |
| --- | --- |
| 0 | 成功（含 dry-run 与无操作） |
| 1 | 未预期异常 |
| 2 | 参数、配置、凭据或确认门槛缺失/非法 |
| 3 | 本地工作区、状态机或文件门槛未通过 |
| 5 | 禅道登录或接口失败 |
| 6 | 网络失败 |
| 7 | 禅道任务状态冲突 |
