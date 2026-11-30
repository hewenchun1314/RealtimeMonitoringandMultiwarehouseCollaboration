# 10 前端页面验收

**定位**：在候选版本上启动前端，用浏览器按原单场景验证页面和业务结果；跨端工单同时核对后端实际版本。

**账本阶段**：`frontend.e2e`。

**执行角色**：前端测试 Agent 生成场景与结论；宿主执行浏览器与进程管理。

## 前置

- 前端合回完成（`e2e.after_integration: true` 时），或按配置在合回前验收。
- 前端依赖、浏览器、测试登录就绪；`worker.py e2e-preflight` 通过。
- `e2e.enabled` 为 `true`。

**当前配置 `e2e.enabled: false`**：账本会跳过本阶段直接合回，并在收尾注明「页面验收已跳过」。开启前先完成 E2E 预检。

## 怎么做

1. 从禅道原单提取页面、操作、数据条件和预期结果，写成场景 JSON：`entry_path` 加 `cases` 或 `steps`，每项从 `navigate` 起步，至少一个业务断言。
2. 在回执给定的 `frontend/e2e-<attempt_id>/host-request.json` 只写 `attempt_id` 和 `scenario` 相对路径。
3. 宿主从已合回提交建隔离目录、启动前端，复用测试登录状态，并在候选应用的 JS/CSS 响应上打一次性标识。
4. 主会话读本次运行目录的 `playwright.json`，登记 `browser_receipt`、`versions`、逐任务结果；跨端补 `backend_versions`。
5. 功能问题 `repair_required: true` 交对应开发；环境问题记 `e2e_blocker`（含 `stage`、`reason`、`cases: "not-run"`）。

动作与断言：`navigate`/`click`/`input`，`wait-for`、`assert-visible`、`assert-hidden`、`assert-text`、`assert-count`，超时 0–30000 毫秒，默认 10000。虚拟列表可用 `scroll_container` 逐屏查找。

## 可改点

| 想改什么 | 改哪里 | 注意 |
| --- | --- | --- |
| 是否做页面验收 | `e2e.enabled` | 关闭后收尾必须注明跳过 |
| 合回前还是合回后验收 | `e2e.after_integration` | 当前为合回后 |
| 执行器 | `e2e.runner` | 当前 `playwright`；旧 AgentLimb 回执仍可读 |
| 启动命令与端口 | `e2e.start_command`、`e2e.startup_ports` | 端口改动同步 `startup_routes` 与就绪路径 |
| 按路由启动哪些应用 | `e2e.startup_routes`、`startup_readiness_paths` | 未配置的页面会回退到完整启动命令 |
| 线上地址转本地 | `e2e.source_origins` | 原单里的完整链接按这里匹配 |
| 登录与工区 | `e2e.login.path`、`e2e.default_work_area`、`.local/e2e-login.json` | 登录失效先补凭据，不要改断言绕过 |
| 接单前预检项 | `e2e.playwright.intake_gate`、`preflight_*` | `intake_gate: false` 时预检不作为接单条件 |
| 浏览器渠道 | 环境变量 `ZENTAO_PLAYWRIGHT_CHANNEL` | Linux/macOS 首次需 `npx playwright install chromium` |
| 本阶段时限 | `development.step_timeout_minutes.e2e`（当前 90 分钟） | 含启动、登录、选工区和场景执行 |
| 原单怎么写 | [前端E2E操作手册](../../前端E2E操作手册.md) | 给需求方的写法说明，与本文件配套 |

## 证据

- `browser_receipt`、`playwright.json` 的逐用例 `status`（`passed`/`failed`/`blocked`）。
- `versions`：每个候选应用的实际构建；跨端加 `backend_versions`。
- 实际工区、样本案例与井、页面读到的值；失败时保留 `browser-trace.zip`。

## 失败

| 情况 | 处置 |
| --- | --- |
| 候选版本上的业务断言失败 | 功能问题，`repair_required: true` 交开发，修复后重跑原用例 |
| 登录失败、服务未起、版本不符、测试数据缺失 | 环境阻断，登记 `e2e_blocker`，不判代码问题 |
| 新旧资源混用 | 记录环境受阻，先解决候选加载问题 |
| 超时 | `timed_out`，确认浏览器和前端进程停止后登记 |

## 延伸

- 协议：[e2e.md](../../../.agents/skills/zentao-autodelivery/references/e2e.md)
- 操作手册：[前端E2E操作手册.md](../../前端E2E操作手册.md)
- 下一阶段：[12 推送与发布](../12-推送与发布/README.md)
- 阶段索引：[流程 README](../README.md)
