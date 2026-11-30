# 12 推送与发布

**定位**：把已合回并验收的提交推到远端，按配置发布镜像并核验运行环境。当前三项能力全部关闭，本节用于开启和排障。

**账本阶段**：`<端>.push`、`backend.deploy`、`frontend.deploy`。

**执行角色**：工单启动器、Git 推送执行器、后端部署执行器、前端部署 Agent、发布执行器。

## 前置

- 本端验收通过，`integration` 已登记 `merged_versions`。
- 已按授权核对目标远端分支、镜像仓、集群与凭据。

## 怎么做

### 推送

1. 领取快照的 `runtime.git_push_enabled` 为真时，逐仓推送验收并合回的 SHA；该端没有镜像部署时也要推。
2. 推送前核对快照、当前配置和分支核验回执一致。
3. 推送后读回远端，登记远端 SHA；远端已包含该提交时登记已有版本。
4. 单仓分叉、权限不足或目标错误时记该仓失败，保留其他仓结果。

### 发布

后端与前端机制不同，分别见：

- [后端部署](后端部署.md)
- [前端发布](前端发布.md)

## 可改点（总表）

| 想改什么 | 改哪里 | 注意 |
| --- | --- | --- |
| 是否推远端 | `runtime.git_push_enabled` | 当前 `false`；开启前先在测试单核对远端 SHA |
| 是否发布后端/前端 | `services.<键>.deployment.enabled`、`development.frontend_bundle.deployment.enabled` | 当前均 `false` |
| 后端发布超时 | `development.step_timeout_minutes["backend.deploy"]`（当前 60 分钟） | 键名带点，写在 JSON 字符串里 |
| 前端发布超时 | `development.step_timeout_minutes["frontend.deploy"]` | 未配置时用默认值 |
| 发布目标与镜像 | 见两份子文档 | 改目标属交付配置变更，先在测试环境验证 |

## 证据

- 远端 SHA、推送读回结果；部分失败时逐仓记录。
- 镜像摘要、Harbor 读回、Deployment 版本、Ready Pod 与健康检查结果。
- 证据目录：`items/<marker>/git-delivery/attempts/`、`items/<marker>/frontend-releases/`。

## 失败

| 情况 | 处置 |
| --- | --- |
| 推送分叉或权限不足 | 记录该仓失败，不强制推送 |
| 镜像已推送但部署未完成 | 原尝试证据保留，重试时先对账 |
| 健康检查未通过 | 登记「待验证」，不以部署成功替代业务验收 |
| 凭据或 kubeconfig 缺失 | 环境阻断，补齐后重试 |

## 延伸

- Git 交付：[branches.md](../../../.agents/skills/zentao-autodelivery/references/branches.md)
- 后端部署协议：[backend.md](../../../.agents/skills/zentao-autodelivery/references/backend.md#后端自动部署)
- 前端发布协议：[frontend-release.md](../../../.agents/skills/zentao-autodelivery/references/frontend-release.md)
- 下一阶段：[13 收尾与回写](../13-收尾与回写/README.md)
- 阶段索引：[流程 README](../README.md)
