# 海能发地质工程一体化 · 禅道无人值守交付

监测进程扫描需求和 Bug，按优先级排队，为每张新单建立一个 Codex 会话。工单依次完成材料核对、拆分、开发、独立验证、合回及配置的推送和部署。阶段结果、收尾结论和附件通过持久队列回写原单。处于评审中且材料齐全的需求可直接开工。

## 接手海能发工作区

父仓库用 `.gitmodules` 登记 `srv-workspace` 和 `tet-datapool`。新检出时按需从根目录运行 `git submodule update --init -- srv-workspace tet-datapool`。前端基座 `aggregation-platform-4` 单独检出到同名目录。 [前端仓库](https://cnb.cool/tetlab/internalrd/frontend/micro-app-root/aggregation-platform-4)

通用安装、禅道授权、只读检查和定时任务配置见独立 Skill 的[接入说明](ai-end-to-end-process/zentao-ai-autodelivery/references/setup.md)。本工作区将 Skill 源码检出在 `ai-end-to-end-process/`，已安装的副本也包含接入说明。复用到其他项目时，从 Skill 自带的模板开始。 [独立 Skill 源码仓库](https://cnb.cool/tetlab/internalrd/frontend/front-end-tool/ai-end-to-end-process)

本机配置在 `.local/zentao-project.json`。接手时按实际禅道项目及产品、接单账号、仓库路径和目标环境填写，将本机定时任务绑定到海能发工作区。网页测试登录、钉钉和部署凭据按本机配置的 `credentials` 分组填写。

## 提交工单

- 需求材料放在需求仓库的 `requirements/` 下。在该需求目录的 `intent.md` 中写清目标和验收条件，在禅道原需求的描述中写明材料目录。
- Bug 在原单写明复现步骤、实际结果和预期结果。当前项目接收指派给 `DOt-hwc` 的 `active` Bug，以及 `reviewing` 或 `active` 需求。
- 原单备注可查看阶段结果。进度页可查看本地拆分项、已合回版本、阻断原因和待回写数。

## 运行记录

在用账本位于 `.local/zentao-delivery-v2/workflow.sqlite3`，进度页为同目录下的 `status.html`。每单的证据和派发日志保存在 `items/<marker>/`。接手在途工单时沿用原账本和工单目录。

父仓库原有的 `.agents` 目录及本项目的旧配置底稿归档在 `.local/zentao-archive/parent-project-agents/`。旧版 Skill、试验目录和旧凭据备份也保存在 `.local/zentao-archive/`。早期账本和原有工作树保存在 `.local/zentao-delivery/`，恢复历史工单时使用其原路径。

## 海能发交付入口

- 前端入口由[聚合平台基座](aggregation-platform-4/AGENTS.md)维护。海能发整包覆盖构建的本机配置使用 `development.frontend_bundle.deployment.base_image_source: deployment`，以当前目标镜像为底图。
- 后端按[服务工作区指引](srv-workspace/AGENTS.md)定位本单服务，由各服务仓库登记自己的入口，例如 [Smart-Geo](srv-workspace/smart-geo/AGENTS.md)。

入口的宿主配置、验收要求和启用流程见 Skill 的[项目交付入口说明](ai-end-to-end-process/zentao-ai-autodelivery/references/project-delivery.md)。
