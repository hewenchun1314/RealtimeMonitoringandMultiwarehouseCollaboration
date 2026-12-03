# 项目交付入口

项目 `AGENTS.md` 用一个 `zentao-delivery` JSON 代码块登记入口。支持 `frontend_e2e`、`frontend_image` 和 `backend_image`。项目发布模式还读取 `frontend_image_push`、`frontend_deploy`、`backend_image_push` 和 `backend_deploy`。每个值是 `['node' 或 'python', 仓库相对脚本路径]`，实际声明使用 JSON 双引号。宿主从已授权提交读取文档及代码，按 `--request <JSON文件> --result <JSON文件>` 调用。项目可以在文档正文描述项目约定和业务操作。

## E2E

输入含 `operation`、`entry_path`、`versions`（应用与合回提交）、`gateway`（适用时为后端交接网关）。`operation` 为 `frontend_e2e` 或 `frontend_e2e_preflight`。入口返回 `origin`（回环 HTTP 地址）与 `start_command`（参数数组）。可提供 `startup_ports`、`application_ports`、`readiness_path`、`startup_env`、`login`、`selectors`、`platform_entry_path`、`work_area_path`、`default_work_area` 和 `diagnostic_prefixes`。领取前诊断可在输出中指定 `preflight_entry_path` 与 `preflight_checks`。单应用可以沿用 `origin` 的端口。需要登录时，在宿主的 `e2e.login.username` 配置测试账号，项目入口只提供登录路径和表单选择器。无需登录的项目可省去登录和工区字段。

业务场景仍按原单编写。受控浏览器按本次合回版本执行，宿主独立核验业务用例结果、实际加载资源和进程回收。默认使用受监管的本地监听进程和浏览器响应核验版本。已有 Node 微前端项目可申请 `witness: 'node'`，复用启动标记取证。

## 镜像构建

输入含 `operation`、`attempt_id`、`marker`、`source_root`、`output_directory`、`versions`、`platform` 和宿主预留的 `image_tag`。前端另有 `applications` 和适用的已核验 `base_image`。后端另有 `service`、`service_path` 和 `dependencies`。`tool_roots` 提供单独授权的仓外工具副本。

完整构建可以省略底图配置。基于当前部署镜像覆盖部分应用的项目设置 `development.frontend_bundle.deployment.base_image_source` 为 `deployment`，同时登记同仓库的固定摘要 `base_image` 和发布目标。宿主解析当前目标镜像摘要并记入本次请求，构建和恢复使用同一底图、标签和目标基线。

入口在输出目录生成只含一个镜像的 Docker 保存归档。结果 JSON 记录 `attempt_id`、`versions`、`platform`、`archive`（输出目录内相对路径）。镜像必须有预留标签和 `io.zentao.versions` 标签，后者为应用或服务提交映射的 JSON。后端镜像还应标注 `org.opencontainers.image.revision` 为服务提交 SHA。宿主独立读取归档核验标签、版本、架构和实际镜像摘要，然后按原有授权与发布回执流转。

## 项目推送和部署

以 `runtime.project_release_mode: project` 启用项目发布入口。镜像仓库仍在该项目的授权配置登记。部署目标在前端 `deployment.project_release` 或后端所选 `deployment.targets.<目标>.project_release` 登记，格式为 `{"id":"稳定目标标识","options":{}}`。`options` 保存项目驱动需要的非凭据参数。海能发用 Rancher 集群、上下文、命名空间、工作负载和容器配置。其他项目可用同样的目标对象登记自己的部署系统。前端只推镜像时可以省去部署目标和部署入口。

推送入口收到已核验的标签及 `config_digest`，执行 `apply` 时还会收到只读 `archive`。部署入口收到仓库与不可变摘要组成的镜像引用、已核验的镜像摘要和批准的目标。入口回传 `operation_id`、`target_id`、`image` 与 `state`。`absent` 表示已确认该效果还未产生，`pending` 表示仍需对账，`ready` 表示已取得匹配的发布证据。推送 `ready` 还要回传仓库读回的 `digest` 与 `config_digest`。部署 `ready` 要回传已部署的 `digest` 与 `evidence`。覆写构建的部署入口还支持 `baseline`，核对当前目标并回传 `base_image` 和 `expected_previous_image`。

宿主先运行 `probe`，确认 `absent` 才按当前工单授权调用 `apply`，随后再探测实际结果。构建、推送及部署分别保存证据。部署中断后，恢复流程核对已经推送的镜像摘要、再探测原部署操作。已有写入记录但目标版本发生漂移时，宿主保留原操作标识并登记待核对。海能发 Smart-Geo 的项目发布入口通过 `runtime.project_delivery_tools` 登记 `publication-driver`，固定前端仓 `scripts/zentao-publication.py` 的文件摘要。前端基座从自己的授权提交读取同一个脚本。

## 宿主执行器

内置执行器示例中的路径和摘要需替换为已授权的实际值。其首项也可直接是组织提供的隔离启动器。

```json
[
  "/absolute/path/to/python",
  "/absolute/path/to/project_delivery_container.py",
  "--image",
  "sha256:<本机已安装的执行镜像摘要>",
  "--network",
  "project-builders",
  "--builder-host",
  "tcp://dedicated-build-engine:2375"
]
```

执行器接收 `--request <宿主清单>`。清单声明操作类型、项目脚本参数数组、固定入口副本、源码目录、输出目录和截止时间。执行器将入口及源码作为只读输入，输出目录由本次运行独占。需要在源码目录生成制品的构建入口应先复制到自己的临时空间。内置执行镜像需提供 `timeout` 及所选解释器，构建用途还需安装项目采用的工具。内置执行器将私有网络中的专用构建引擎地址传给镜像入口，宿主发布器单独持有镜像推送和集群凭据。E2E 配置入口容器不使用构建网络。

`runtime.project_delivery_e2e_executor` 是独立的被测服务启动器，首项也是绝对路径。它接收 `--request <宿主清单>`，按清单的 `argv`、`cwd` 和 `env` 在受限 OS 身份或等效隔离环境中运行已合回的源码，仅授予测试所需的文件与网络访问。被测服务必须保持为启动器的受监管子进程，并在本机监听清单列出的端口，以便宿主核验监听进程和回收结果。宿主浏览器单独处理测试登录状态。

`runtime.project_publish_executor` 和 `runtime.project_deploy_executor` 是宿主授权的执行器命令数组。启动清单中的 `authorization` 包含 `action`、`operation_id`、`target` 和 `image`。发布执行器据此授予该目标的短期只读或写入权限，推送与部署分别使用适合本阶段的凭据范围。入口、脚本参数和镜像归档由宿主提供，脚本运行在各自的受限执行环境内。

切换模式时，已领取工单从快照恢复。宿主每次执行仍核对当前仓库、入口提交、工具及发布授权。运维先验证海能发的微前端和 Smart-Geo，再用独立单仓和非 Maven 服务核对跨项目行为。
