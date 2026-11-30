# Orca 禅道自主研发入口

由 Orca 的 `zentao-monitor` 定时启动 `scan`，让 `zentao-lead` 在独立工单对话里用原生 Bot 消息调度评审、架构、开发、测试与合回。`run.py` 管理阶段、版本、并发、去重、试点 Git 合回和原单备注回执。角色指令见 [roles.md](roles.md)。

## 配置来源

基础配置优先使用 `--project-config` 显式路径，其次 `ORCA_PROJECT_CONFIG`，最后读主仓 [`.agents/zentao-project.json`](../.agents/zentao-project.json)。配置里的相对工作区按配置文件所在目录解析。凭据仍由现有禅道客户端在宿主读取，Bot 的角色和工单回执无需保存凭据。

| 配置块 | Orca 读取的内容 |
| --- | --- |
| `zentao` | 实例、项目或产品的归属范围、正式指派名单、需求和 Bug 状态。试点工单同时满足独立配置与正式范围排除检查。 |
| `workspaces` | 需求仓、前端基座、后端父仓。 |
| `runtime` | `worker_git_write_repositories` 限制可写仓库。`sync_requirement_before_review` 决定 Story 从隔离的 Git 上游快照还是本地已提交版本读取。 |
| `development` | 工单端别、并发与重试上限。前端应用和后端服务键对应仓库路径和业务目标分支，配置验收命令采用相应 E2E 或单测超时。 |
| `backend_dependencies` | 项目记录的依赖位置和授权，可写依赖带独立交付映射。 |
| `e2e` 与仓库指引 | 已有页面、服务与 Playwright 约定供测试 Bot 选用。试点可配置需要实际通过的命令。 |
| `monitor`、部署、钉钉 | Orca 定时频率由 Orca 定时任务设置。本轮只执行到本地合回和原单备注读回。 |

试点配置必须通过 `--profile` 或 `ORCA_DELIVERY_PROFILE` 显式指定。设置独立 `state_dir`、禅道项目 ID、工单 ID 白名单、标题前缀、指派人过滤、隔离业务仓路径与合回分支、逐仓验收命令。配置一经领取会记录内容摘要，改变配置后需使用原配置续办，避免途中切换范围。

```json
{
  "state_dir": "E:/orca-pilot/state",
  "zentao": {
    "project_id": "2",
    "identity_allowlist": ["bug:123"],
    "assignees": [""],
    "title_prefix": "【Orca自主研发演练】"
  },
  "repositories": {
    "frontend:sso": {
      "path": "E:/orca-pilot/sso",
      "integration_branch": "codex/orca-pilot"
    }
  },
  "verification": {"frontend:sso": ["node", "E:/orca-pilot/verify.cjs", "{worktree}"]},
  "allow_push": false,
  "deploy": false
}
```

工作树和候选提交在各自隔离仓下，业务目标分支来自现有配置，试点实际合回使用显式分支覆盖。原单写入带稳定操作标识，写入结果不明时先读原单。CLI 可用 `python -B orca_delivery/run.py --profile <path> scan` 查看本轮工单键。实际 `dispatch` 在已启动的 Orca Bot 会话内调用，使用运行时的发送身份。
