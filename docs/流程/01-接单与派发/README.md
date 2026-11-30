# 01 接单与派发

**定位**：定时扫描禅道，按优先级排队，复核接收条件，为一张单占住名额并创建专属会话。

**账本动作**：`claim` 的 `scan`、`reserve`，以及工单动作 `bind`、`start`。

## 前置

- `.agents/zentao-project.json` 已核对：实例可达、范围正确、`assigned_to_accounts` 非空。
- 初始化时已按 [AGENTS.md](../../../AGENTS.md) 自动执行 `setup-monitor.py enable`，`setup-monitor.py status` 显示 `phase: ready`。
- 本机禅道凭据在 `.local/zentao-credentials.json`，Codex 已登录。

## 怎么做

```text
python -B .agents/skills/zentao-autodelivery/scripts/monitor.py --once       # 单次扫描
python -B .agents/skills/zentao-autodelivery/scripts/monitor.py --watch      # 常驻监测
python -B .agents/skills/zentao-autodelivery/scripts/monitor.py --recheck bug 2 --project-id 2   # 复核队首详情
```

初始化进入时先跑 `setup-monitor.py status`，向用户说明定时任务是否在运行；只有 `not_installed` 或 `stopped` 才执行 `enable`，`starting`、`ready`、`blocked` 都不重复注册。

1. 首次完整扫描只登记历史基线，返回 `baseline`；之后的完整扫描返回 `scanned`，只处理新增单。
2. 扫描只产出队列，不派发。派发前对队首做详情复核：项目/产品归属、指派人、状态、适用预检。
3. `reserve` 拿到名额后保存 `request_id`、`expires_at`、`marker`、`chat_id`。
4. 启动器 `worker.py prepare --marker <marker>` 创建就绪会话并读回会话 ID，`bind` 绑定后 `start`。
5. 启用 `runtime.require_unattended_approval` 时，`runtime_check` 必须返回 `runtime_unattended` 才允许派发。

部分扫描不覆盖已有队列；扫描不完整时保留队列等下轮，不要手工补队列。

## 可改点

| 想改什么 | 改哪里 | 注意 |
| --- | --- | --- |
| 接哪个实例、项目、产品 | `zentao.base_url`、`project_name`、`scope_mode`、`product_id` | 改完先跑只读核验，确认项目 ID 和产品 ID |
| 接谁的、接哪些状态 | `zentao.assigned_to_accounts`、`accepted_statuses` | 某类填 `[]` 即暂停接收该类 |
| 扫描间隔 | `monitor.interval_minutes` | 当前 60 分钟；实际唤醒由系统定时任务决定 |
| 启停监测 | `python -B setup-monitor.py enable / status / pause` | `enable` 会先做无派发扫描建基线 |
| 初始化时是否自动建监测 | [AGENTS.md](../../../AGENTS.md)「初始化时自动建监测」 | 默认自动执行 `enable`；前置不满足时只报阻塞，不建任务 |
| 同时处理几张单 | `development.max_concurrent_items` | 当前 1 张；调大前先确认机器与账号承受能力 |
| 派发前是否要求无人值守策略 | `runtime.require_unattended_approval` | 关掉会允许需审批的会话接单，不建议 |
| 队列排序规则 | `references/workflow-cli.md` 的 `scan` 约定与 `claim.py` | 默认小数字优先级优先，同级按发现顺序 |

## 证据

- 扫描：`scan_id`、`observed_at`、`complete`、项目 ID、命中数量。
- 领取：`request_id`、`expires_at`、`marker`、已有 `chat_id`。
- 现场：`.local/zentao-delivery-v2/status.html` 的「最近一次完整扫描」，同目录 `monitor-runs/`。

## 失败

| 回执 | 处置 |
| --- | --- |
| `queue_changed` / `stale_check` | 重新复核队首，不要沿用旧快照 |
| `busy` | 名额被占，保留队列等下轮 |
| `source_verification_required` / `scope_mismatch` / `not_eligible` | 原单归属与配置不符，回查项目/产品 ID 与指派人 |
| `runtime_requires_approval` / `runtime_unverified` | 本单不派发，调整会话策略后再用新请求续接 |
| 登录或分页失败 | 查 `.local/zentao-credentials.json`、实例 REST v2 接口开放情况、已读页数 |

## 延伸

- 协议：[workflow-cli.md](../../../.agents/skills/zentao-autodelivery/references/workflow-cli.md#claim-接单)
- 启动器：[worker.md](../../../.agents/skills/zentao-autodelivery/references/worker.md)
- 接入与只读核验：[配置与试单.md](../../配置与试单.md)
- 阶段索引：[流程 README](../README.md)
