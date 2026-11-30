# 07 单元测试

**定位**：在已登记的候选版本上跑单元测试，证明改动通过本端测试；测试框架、命令和超时都在本目录维护。

**账本阶段**：`<端>.unit_test`。

**执行角色**：本端开发 Agent（不得自行提交代码）。

## 前置

- `coding` 已登记 `versions`，候选 SHA 可定位。
- 工作树内依赖已就绪（后端 Maven/Dotnet/uv 缓存，前端 `node_modules`）。

## 怎么做

1. 对有效 coding 的同一 `versions` 跑测试，不换版本、不重新提交。
2. 把实际命令、退出结果、通过/失败用例数写入 `verification`。
3. 成功则本阶段完成；需要改代码或补测试时以 `failed` + `repair_required: true` 登记，回到同端 coding。
4. 返工产生新候选后，单测、审查和后续验收都按新 SHA 重跑。

两端执行方式不同，分别见：

- [后端单元测试](后端单元测试.md)
- [前端单元测试](前端单元测试.md)

## 可改点（总表）

| 想改什么 | 改哪里 | 注意 |
| --- | --- | --- |
| 后端测试框架或命令 | `development.backend_bundle.services.<服务键>.test_command` | 详见 [后端单元测试](后端单元测试.md) |
| 后端依赖仓的测试命令 | `backend_dependencies.<依赖键>.delivery.test_command` | 仅在依赖为 `writable` 且列入计划时生效 |
| 前端测试框架或命令 | 应用仓库 `package.json` 的测试脚本 | 详见 [前端单元测试](前端单元测试.md) |
| 测试超时 | `development.step_timeout_minutes.unit_test`（当前 45 分钟） | 单次尝试上限 |
| 覆盖率或必测范围要求 | 本目录对应端文档的「通过标准」 | 改口径要同时改验收和审查的核对方式 |

**配置快照提醒**：工单领取时保存配置快照，改配置只对之后领取的工单生效；已在跑的单沿用领取时的命令。

## 证据

- `versions`：被测试的候选 SHA。
- `verification`：命令、工作目录、退出结果、用例统计、失败用例名。
- 返工时保留上一轮有效结果，并说明失效原因。

## 失败

| 情况 | 处置 |
| --- | --- |
| 测试断言失败、需要改代码 | `repair_required: true`，回同端 coding |
| 编译或依赖缺失、环境不可用 | 按普通失败重试原验证，不改代码 |
| 超过时限 | `timed_out` + `stop_confirmed` + `stop_evidence`，确认进程停止后才释放名额 |
| 测试命令本身写错 | 修配置或脚本，属环境问题；不要用改测试通过的方式绕过 |

## 延伸

- 协议：[stages.md](../../../.agents/skills/zentao-autodelivery/references/stages.md#新领取的工单)
- 后端运行入口：[backend.md](../../../.agents/skills/zentao-autodelivery/references/backend.md)
- 下一阶段：[08 代码审查](../08-代码审查/README.md)
- 阶段索引：[流程 README](../README.md)
