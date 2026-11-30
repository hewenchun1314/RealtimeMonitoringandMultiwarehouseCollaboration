# 09 后端验收与联调

**定位**：在真实运行的后端版本上验证接口和业务用例；跨端工单在这一阶段把可调用的版本和联调文档交给前端。

**账本阶段**：`backend.acceptance`、`handoff`（仅跨端）。

**执行角色**：后端测试 Agent 做验收；主会话办理交接。

## 前置

- `backend.code_review` 已通过，候选 `versions` 有效。
- 服务能按配置启动，依赖的数据库或网关可达。

## 怎么做

### 服务验收

```text
python -B .agents/skills/zentao-autodelivery/scripts/service_runtime.py start --marker <marker> --service <服务键> --workspace <服务工作树>
python -B .agents/skills/zentao-autodelivery/scripts/service_runtime.py check --marker <marker> --service <服务键>
```

1. 按 `start.argv` 启动服务，`start.jar` 匹配唯一产物，`start.env` 传环境变量。
2. `check` 读取 `acceptance.url`，要求 2xx，再按计划跑业务用例。
3. 用版本接口或受控启动工作树确认被测对象就是本次候选。
4. 提交 `versions`、`verification`、`verified_tasks`，逐项结果写入 `task_results`。

### 跨端交接

1. 后端合回后，在 `items/<marker>/round-<n>/backend/handoff.md` 写联调文档：关联任务、接口约定、版本、启动与连接方式、测试数据、成功请求与响应、错误场景。
2. 提交 `evidence.document`（绝对路径）、`backend_versions`、`environment`、`verification`。
3. 启用部署时补 `deployment` 服务映射和共同 `gateway_url`。
4. 交接通过后，前端按同一环境和版本做联合验收。

## 可改点

| 想改什么 | 改哪里 | 注意 |
| --- | --- | --- |
| 健康检查地址与超时 | `services.<服务键>.acceptance.url`、`acceptance.timeout_seconds` | 当前各服务 10 秒 |
| 启动参数、端口、环境变量 | `services.<服务键>.start.argv`、`start.env`、`start.jar` | 端口改动要同步 E2E 与网关配置 |
| 外部依赖服务 | `backend_dependencies` 的 `access`、`delivery` | `writable` 才允许改上游；`read_only` 只查阅 |
| 联调文档必写内容 | 本文件「跨端交接」 | 前端只依赖这份文档开始联合验收 |
| 验收用例口径 | `plan.md` 与 `task_results` | 用例要能对应任务编号 |
| 本阶段时限 | 由本次尝试时限与 `acceptance.timeout_seconds` 共同约束 | 超时先确认服务进程已停止 |

## 证据

- 受验版本：服务键到候选 SHA（交接时为已合回 SHA）。
- HTTP 检查结果、业务用例请求与响应、错误场景结果。
- `task_results` 的 `passed` / `failed` / `pending` 及证据路径。
- 交接文档路径与 `environment` 地址。

## 失败

| 情况 | 处置 |
| --- | --- |
| 连接失败、端口占用、数据库不可达 | 环境问题，修复后重试原验证 |
| 业务断言不符、接口返回错误 | 代码问题，`repair_required: true` 交后端开发 |
| 交接受阻（版本未合回、环境不可用） | 记录依赖交接的任务，前端可继续独立任务 |
| 部分验收通过 | 逐项记录通过、待验证与受阻范围 |

## 延伸

- 协议：[backend.md](../../../.agents/skills/zentao-autodelivery/references/backend.md)
- 阶段交付证据：[stages.md](../../../.agents/skills/zentao-autodelivery/references/stages.md#新领取的工单)
- 下一阶段：[11 合回](../11-合回/README.md) 或 [10 前端页面验收](../10-前端页面验收/README.md)
- 阶段索引：[流程 README](../README.md)
