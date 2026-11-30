# 13 收尾与回写

**定位**：给本轮一个明确结论，回写禅道原单，发送通知，刷新看板，释放名额。

**账本动作**：`complete`，以及 `writeback_claim` / `writeback_send` / `writeback_confirm` 的待回写队列。

**执行角色**：主会话登记结论；监测进程执行回写与通知。

## 前置

- 本单各阶段已有终态；受控进程已停止或隔离。
- 待回写的备注与附件已在本地生成。

## 怎么做

1. 汇总本轮结论：已交付、待补材料、待验证、阻断、主动停跑。
2. 调用 `record complete`；有阻断时给本地 `blockers_path`，有协作者可达位置时再给 `blockers_location`。
3. 监测进程领取待回写记录，通过 `POST /actions/comment?objectType=story|bug&objectID=<ID>` 写备注，通过 `POST /files` 关联附件到同一原单。
4. 发送前后都用 `GET /stories/<ID>` 或 `GET /bugs/<ID>` 读回历史与附件，核对操作编号、正文、作者和附件内容。
5. 核对结果后 `writeback_confirm`；发送结果不明时只读回、不重发。
6. 首次实际开工和每轮收尾发送钉钉通知；看板刷新本地快照。

## 可改点

| 想改什么 | 改哪里 | 注意 |
| --- | --- | --- |
| 是否发钉钉 | `notifications.dingtalk.enabled` | 当前 `false`；先 `dingtalk_notify.py configure` 配群 |
| 通知时机 | 本文件「怎么做」与 `dingtalk_notify.py` | 默认首次开工与每轮收尾 |
| 结论口径 | 本文件「结论」 | 四类结论不能混用 |
| 回写备注与附件内容 | 本文件「怎么做」与 `writeback.py` | 必须来自本轮实际证据 |
| 看板路径 | `.local/zentao-delivery-v2/status.html` | `ai流程/` 里的旧路径已过时 |
| 回写重试与租约 | `workflow-cli.md` 的 `writeback_*` 动作 | 到期失去发起权，先 reconcile 再补发 |

## 结论

| 结论 | 含义 | 典型场景 |
| --- | --- | --- |
| 已交付 | 适用阶段全部通过 | 验收、合回、已启用的推送发布都完成 |
| 待补材料 | 缺需求文件或关键信息 | 材料核对 `missing` |
| 待验证 | 有未完成的外部验证 | 页面验收跳过、部署未就绪、联合验收受阻 |
| 阻断 | 关键条件无法满足 | 环境、权限或接口不可用 |
| 主动停跑 | 用户明确要求停止 | 已登记原尝试终态且进程归零 |

## 证据

- 原单读回结果：备注操作编号、正文、附件列表与内容。
- `dingtalk_notifications` 表的发送结果与尝试次数。
- 本轮 `blockers.md`、看板快照。

## 失败

| 情况 | 处置 |
| --- | --- |
| 备注已发送但回执丢失 | 只读回核对，确认已写入后 `writeback_confirm` |
| 附件上传失败 | 保留本地文件与失败原因，下轮补发 |
| 钉钉发送失败 | 保留待发记录，按尝试次数重试，不阻塞结单 |
| 看板未刷新 | 查账本是否写入，必要时重跑 `status_board.py` |

## 延伸

- 协议：[workflow-cli.md](../../../.agents/skills/zentao-autodelivery/references/workflow-cli.md#record-阶段执行和写回)
- 结论与异常：[14 异常与恢复](../14-异常与恢复/README.md)
- 阶段索引：[流程 README](../README.md)
