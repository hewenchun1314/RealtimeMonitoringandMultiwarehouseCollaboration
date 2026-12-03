# 海能发地质工程一体化 · 禅道无人值守交付

监测进程扫描需求和 Bug，按优先级排队，为每张新单建立一个 Codex 会话。工单依次完成材料核对、拆分、开发、独立验证、合回及配置的推送和部署。阶段结果、收尾结论和附件通过持久队列回写原单。处于评审中且材料齐全的需求可直接开工。

## 启动

从仓库根目录运行。需要 Python 3.11+、Git、已登录的 Codex CLI，以及工单所涉及的仓库和工具。前端验收需要前端工作区的 Playwright 依赖、本机测试浏览器和本地测试登录配置，发布需要可访问的镜像仓库和部署环境。

1. 将 [.agents/zentao-project.json](.agents/zentao-project.json) 作为底稿复制到 `.local/zentao-project.json`。在本机文件中核对禅道地址、项目/产品、接单账号、仓库和目标环境。监测脚本优先读取本机文件，显式设置 `ZENTAO_DELIVERY_CONFIG` 时使用指定文件。
2. 在本机配置的 `credentials` 下填写 `zentao`（`username`、`password`）。网页测试登录用 `e2e`（`username`、`password`），钉钉通知用 `dingtalk`（`webhook`、`signing_secret`），`kubectl` 部署用 `kubeconfig`（原 YAML 文本）。后端版本探针可在 `backend_http` 下按 `http_credential_ref` 保存 `base_url`、`username`、`password`。认证 Rancher MCP 用 `rancher_mcp`，键与目标配置的 `mcp_bearer_token_env` 对应。只填已使用的凭据。项目本机文件由 Git 忽略，工单账本快照排除整个 `credentials` 段。
3. 需要诊断 Codex 环境时运行 `python .agents/skills/zentao-autodelivery/scripts/worker.py probe`。可通过项目配置 `runtime.codex_cli` 指定可执行文件。
4. 运行以下命令启动持续监测。一次扫描、派单及回写使用 `--once`。仅扫描入队可省略参数。持续监测可在 Codex 桌面关闭后运行。

```sh
python .agents/skills/zentao-autodelivery/scripts/monitor.py --watch
```

首次完整扫描将已有符合范围的单登记为基线。以后新发现的单才进入队列。每张单由原会话续接，启动、绑定、阶段尝试和外部写入都有可核对的记录。监测间隔由 `monitor.interval_minutes` 配置，执行中的工单和待回写事项在扫描间隔内也会被核对。单次模式派出独立的工单进程，后续补发和调度由下次监测处理。

## 提交工单

- 需求材料放在需求仓库的 `requirements/` 下。在该需求目录的 `intent.md` 中写清目标和验收条件，在禅道原需求的描述中写明材料目录。
- Bug 在原单写明复现步骤、实际结果和预期结果。当前项目接收指派给 `DOt-hwc` 的 `active` Bug，以及 `reviewing` 或 `active` 需求。
- 原单备注可查看阶段结果。进度页可查看本地拆分项、已合回版本、阻断原因和待回写数。

## 运行记录

新账本位于 `.local/zentao-delivery-v2/workflow.sqlite3`，进度页为同目录下的 `status.html`。每单的证据和派发日志保存在 `items/<marker>/`。新入口从空账本建基线，历史目录可独立保留。拆分项只在本地登记。换机时使用本机配置中实际可访问的禅道地址，并配好定时任务所需的宿主环境。

同一项目的一组监测和执行进程使用同一台宿主及本地文件系统，便于恢复原 Codex 会话、仓库状态和进程。SQLite 领取事务与按工单、仓库和浏览器资源的锁允许独立工单并发。结果不明时先核对原版本、操作标识和进程结果，再决定是否续办。

新入账工单使用无项目名前缀的摘要编号。既有编号仍可从原目录、会话和回执恢复。升级监测器和工单执行器后再启动新一轮扫描。

## 接入项目交付入口

`agents_v1` 根据工单选仓结果读取项目 `AGENTS.md`。独立前端把唯一应用的 `repository` 配成 `.`，在其仓库根声明入口。微前端可登记一个提供公共入口的基座。后端服务在自己的仓库根声明镜像入口。只需声明项目已启用的阶段。

```zentao-delivery
{
  "frontend_e2e": ["python", "scripts/zentao-e2e.py"],
  "frontend_image": ["python", "scripts/zentao-image.py"]
}
```

宿主用独立账本验证后，可在项目配置中为新领工单设置 `runtime.project_delivery_mode` 为 `agents_v1`。一并设置以下授权项。

- `runtime.project_delivery_sources` 把仓库键映射到可信 Git 提交，例如 `frontend:web` 和 `backend:smart-geo`。提交包含 `AGENTS.md` 和入口脚本。多仓前端可通过 `runtime.project_delivery_frontend` 指定已授权的公共入口仓库。
- `runtime.project_delivery_executor` 是宿主授权的隔离执行器命令数组，首项为绝对路径。仓库内置 `project_delivery_container.py` 可在已安装的固定摘要镜像中执行入口。E2E 配置脚本在无网络容器运行。镜像构建使用专用 Docker 网络和独立构建引擎，镜像内需包含项目用到的构建工具。
- `runtime.project_delivery_tools` 可按入口仓库登记仓外工具。每个工具提供 `directory` 与 `files`，其中 `files` 为相对文件路径和 SHA-256 的映射。宿主核验文件内容后提供给脚本。

启用前端 E2E 时配置 `e2e.after_integration: true`，并用 `runtime.project_delivery_e2e_executor` 登记受限的被测服务启动器。将宿主的 `ZENTAO_PLAYWRIGHT_MODULE` 指向可信 Playwright 安装。项目入口提供启动、页面和适用的登录流程。只构建单应用镜像的项目可使用自己的 Dockerfile。海能发整包覆盖构建应设置 `development.frontend_bundle.deployment.base_image_source: deployment`，用当前目标镜像作为底图。

使用项目发布入口时，为新单设置 `runtime.project_release_mode: project`，再登记 `runtime.project_publish_executor` 和适用的 `runtime.project_deploy_executor`。项目在 `AGENTS.md` 声明推送及部署脚本，宿主负责授权、调度和分步回执。保留已有路径的配置，直至相应在途工单收尾。[项目交付入口参考](.agents/skills/zentao-autodelivery/references/project-delivery.md)

## 验证

Windows、macOS 和 Linux 使用相同的离线验收入口，需要 Node.js、npm、Python 和 Git。将以下命令中的 `python` 替换为本机 Python 3.11+ 的命令即可。测试使用临时账本、测试仓库、模拟禅道和发布回执。

```sh
python .agents/skills/zentao-autodelivery/scripts/verify.py
```

实机联调使用测试项目及独立配置。在目标宿主建立首次基线，提交新的 reviewing 需求和 active Bug，观察重复扫描、会话恢复、Git 与页面验收，再比对测试集群运行版本、原单备注和附件。资格、工作目录和服务地址均取自该测试环境配置。

运行与接口细节见[工单执行说明](.agents/skills/zentao-autodelivery/SKILL.md)、[账本命令](.agents/skills/zentao-autodelivery/references/workflow-cli.md)、[前端验收](.agents/skills/zentao-autodelivery/references/e2e.md)和[后端验收与发布](.agents/skills/zentao-autodelivery/references/backend.md)。

使用 Codex 定时接单时，把任务绑定到本机的项目工作区，任务提示词见[禅道定时接单指令](docs/禅道定时接单指令.md)。
