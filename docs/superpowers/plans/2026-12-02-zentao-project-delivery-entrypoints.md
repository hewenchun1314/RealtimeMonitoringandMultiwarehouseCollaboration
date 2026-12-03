# 禅道项目交付入口实施计划

> 实现时按批次执行。每项先用隔离测试验证现有行为，再实现并运行回归。步骤以复选框记录。

**目标**　新工单编号去掉项目名前缀。前端 E2E 和前后端镜像构建由项目 `AGENTS.md` 指定入口，自动化平台负责按工单版本执行并核验回执。

**架构**　项目仓库维护交付入口及操作约定。平台沿用选仓结果、工单快照、阶段运行器和原单回写，统一管理受控执行、产物核验和发布授权。

**技术栈**　Python、SQLite、Git、Playwright、Docker；沿用现有测试入口和宿主发布器。

## 第一批　去掉新工单编号前缀

### 任务 1　统一工单编号查找和目录校验

- [ ] 在 `.agents/skills/zentao-autodelivery/scripts/ledger.py` 增加共用的精确查找和工单目录解析。用参数化查询从账本取已登记的 `marker`，再用数据库返回的编号定位 `items/<marker>`。校验编号是安全的单级目录名，拒绝 Windows 保留名和替代数据流。目录存在时，校验解析结果是该编号对应的直接子目录，拒绝软链接或 junction 指向其他工单或外部目录。未知编号要在打开工单日志、操作目录或启动进程前返回。
- [ ] 将 `dispatch_monitor.py`、`worker.py`、`development_git_runner.py`、`material_sync_runner.py`、`frontend_e2e_runner.py`、`agentlimb_e2e.py` 中的固定前缀检查切到共用入口。保留各入口已有的绑定、阶段、尝试号、进程所有权和恢复校验。清点整个 `scripts/` 中接受编号或由编号拼接路径的入口，确认它们使用账本中的规范编号。
- [ ] 在 `test_worker.py`、`test_development_git.py`、`test_material_sync_runner.py`、`test_frontend_e2e_runner.py` 复用临时账本夹具，验证裸摘要和历史编号均可使用。覆盖未知编号、路径分隔符、Windows 特殊名称、跨工单目录链接和错误的绑定或恢复记录，断言进程未启动、对应目录无新增写入。

### 任务 2　新单生成裸摘要

- [ ] 修改 `.agents/skills/zentao-autodelivery/scripts/claim.py` 的 `save_scan`。保留当前哈希输入和长度，生成式改成 `hashlib.sha256(encode((*scope, kind, item_id)).encode()).hexdigest()[:20]`。
- [ ] 保留 SQLite 的去重键和已有 `marker`。原单已入账时，扫描更新原记录。历史单继续从已有目录、原会话和原回执恢复，首扫基线同样遵守原去重语义。
- [ ] 在 `test_monitor_intake.py` 加入同一账本的新单、历史单和重复扫描用例。在 `test_original_writebacks.py` 核对两种编号均按禅道实例、原单类型和 ID 回写。正式切换前更新监测器及其 worker，确认旧版进程退出，再开始生成新编号。需要回退时使用已支持两种编号的版本。

## 第二批　按项目 AGENTS.md 执行交付

### 任务 3　声明、选择并固定项目入口

新增 `.agents/skills/zentao-autodelivery/scripts/project_delivery.py`，负责读取声明、解析仓库相对路径和核验执行入口。调整 `ledger.py`、`claim.py`、`worker.py` 和必要的 `route_execution.py` 调用，把项目入口模式、选择结果和留存位置接进现有阶段。

- [ ] 支持一个明确的 `zentao-delivery` JSON 代码块。项目文档用正文说明做法，代码块只声明入口。微前端项目由基座声明可共享的 E2E 和镜像入口，子应用补充业务路由、样本和验收说明。独立前端在本单所选仓库根目录的 `AGENTS.md` 直接声明两类入口，例如将唯一应用 `web` 的 `repository` 配成 `.`。后端父工作区维护公共约定，所选服务声明自己的镜像入口。以下为拟议格式，脚本为本批新增或封装的入口。

````markdown
```zentao-delivery
{
  "frontend_e2e": ["node", "scripts/zentao-e2e.cjs"],
  "frontend_image": ["node", "scripts/zentao-image.cjs"]
}
```
````

- [ ] 从工单选仓结果定位文档。前端有登记的聚合基座时先读基座再读涉及的子应用。没有基座时直接从所选独立应用仓读取入口，同一个根仓的指引只读取一次。后端先读父工作区再读所选服务。宿主从已登记仓库的授权基线提交读取声明，将入口脚本及其引用文件检出到只读执行目录，将本单合回源码放在独立输入目录。解释器使用宿主登记的 `node` 或 `python`，脚本用仓库内相对路径，后续运行业务参数来自请求文件。阶段证据记录文档及脚本路径、授权基线 SHA 和本单的合回 SHA。恢复或重试使用本次记录。外部操作前重新核对当前授权。
- [ ] 领取快照记录 `runtime.project_delivery_mode`。新入口使用 `agents_v1`，未设置的快照使用既有执行路径。`ledger.py`、`deploy_state.py`、`deploy_control.py` 按领取模式分流配置和执行校验。旧路径保留启动命令、端口、浏览器、底图、前端工具链和后端打包字段校验。新路径由项目入口提供相关操作参数，平台校验阶段开关、仓库及发布目标，并与当前授权比对。入口缺失、重复、越界或不可执行时登记受阻，写明项目、文件及入口键。用省去旧字段的 `agents_v1` 配置验证启动和执行均可通过。
- [ ] 通用调用形式为 `argv + ["--request", request_path, "--result", result_path]`。宿主管理输入、输出目录、进程期限和回执。使用受限账号或隔离环境运行项目入口。构建环境仅获已登记的源码和工具目录、输出目录、独立构建器及所需的只读拉取权限。Harbor 推送和 Rancher 凭据由发布进程单独持有。E2E 仅获得测试身份。通过临时仓夹具测试缺声明、重复键、未授权脚本、路径越界、恢复时入口一致和候选分支改写脚本等情况，并验证构建环境拿不到发布凭据或发布器的 Docker 配置。

### 任务 4　接入项目 E2E

修改 `frontend_e2e_runner.py`、`route_evidence.py` 以及 `worker.py` 的工单提示。在 `aggregation-platform-4/AGENTS.md` 的「禅道工单自动 E2E」写入入口和操作说明。项目脚本放在 `aggregation-platform-4/scripts/zentao-e2e.cjs`，具体子应用沿用已有 `AGENTS.md` 的补充说明。

- [ ] 平台先检出本单已合回的应用提交，沿用工单锁、版本核验和隔离启动目录。请求提供 `marker`、`attempt_id`、应用和提交映射、原单业务场景路径，以及跨端交接核验过的网关。网关作为独立输入，项目入口自行映射成命令行参数、环境变量或代理配置。
- [ ] 项目入口组织启服、就绪检查、业务页面访问和资源版本取证，并在业务需要时执行登录和选工区。海能发入口继续使用现有 Playwright、已配对的测试身份和工区操作，按项目指引掌握 API 路径和诊断范围。`dispatch_monitor.py` 与 `worker.py` 的浏览器诊断按模式路由。启用领取前浏览器检查时，从已登记的前端仓库读取诊断入口。正式工单验收使用合回版本。
- [ ] E2E 结果包含 `attempt_id`、逐用例结果和证据路径。每条用例登记页面、适用的工区和样本，并记录通过、失败或受阻。版本取证复用现有宿主启动证明。项目入口把应用与候选资源的本地地址交给宿主，宿主核对实际启动进程和源码版本。随后用框架支持的响应标识或宿主本地代理加入本次启动的一次性标识，从受控浏览器采集逐应用实际加载的资源。宿主据此核对应用和合回版本，同时检查用例完整性和进程回收，再写入正式回执。
- [ ] 扩展 `test_frontend_e2e_runner.py`、`test_route_evidence.py` 和浏览器测试。覆盖改用另一种网关传参的项目、缺少用例结果、加载旧版本、脚本只返回成功 JSON、复用旧启动证明、跨端网关不符、超时回收，以及历史快照仍使用现有 E2E 路径。

### 任务 5　接入前端镜像构建

在 `aggregation-platform-4/AGENTS.md` 的「禅道工单镜像打包」登记构建入口，建议脚本为 `aggregation-platform-4/scripts/zentao-image.cjs`。修改 `frontend_release_runner.py`、`frontend_release.py`、`deploy_control.py`、`route_evidence.py` 中的构建分支和对应回执校验。

- [ ] 宿主沿用现有合回和远端推送回执作为构建前置，为本单隔离检出应用及提交。构建请求提供应用和提交映射、源码根目录、镜像平台、输出目录，以及项目打包需要的已核验底图引用。
- [ ] 海能发项目入口调用现有 `customized-release`，由项目指引维护 profile、应用与分支清单、补丁脚本及底图使用方式。仓外工具单独登记授权目录和不可变版本标识，由宿主从已固定的 Git 提交或按清单核验文件摘要后提供。完整构建的项目可以省略 `customized-release`、profile 和底图。前端项目构建步骤在输出目录生成可核验的 Docker 镜像归档和构建结果。
- [ ] 宿主读取归档并核对实际镜像配置摘要、平台、预期标签与整组应用提交的来源。授权配置仍提供镜像仓库、集群、工作负载及容器。将 `route_evidence.py` 中按前端工具链 profile 判断标签的逻辑限定在旧执行路径。新入口核对宿主为本次构建预留的标签和已登记的产物回执。
- [ ] 在 `test_frontend_release.py` 和 `test_route_evidence.py` 覆盖项目入口运行、无旧 profile 或底图的完整构建、仓外工具不匹配、归档越界、平台或摘要不符、应用版本缺失、授权撤销及发布结果丢失后的对账。

### 任务 6　接入后端镜像构建

在 `srv-workspace/AGENTS.md` 写公共约定，在 `srv-workspace/smart-geo/AGENTS.md` 登记 Smart-Geo 的构建入口，建议脚本为该服务仓库下的 `scripts/zentao-image.py`。修改 `backend_deploy_runner.py`、`backend_deploy.py`、`deploy_control.py`、`deploy_state.py` 中的构建分支和模式校验。

- [ ] 后端构建请求提供服务键、已合回提交、依赖提交、受验源码目录、镜像平台与输出目录。Smart-Geo 入口继续使用项目的 Maven reactor、运行 JAR、Dockerfile 和固定依赖提交。`agents_v1` 的宿主镜像构建接口接受项目的镜像归档与回执。
- [ ] 前后端构建结果采用同一种格式，包含 `attempt_id`、归档相对路径、镜像平台及源码提交映射。宿主核对归档位置，独立读取镜像配置并计算摘要，记录构建请求、来源和实际产物。对已授权发布，后续 Harbor、Rancher、Pod 就绪和服务健康核验沿现有路径。
- [ ] 前后端的 `agents_v1` 构建使用同一种稳定标签规则，例如 `zt-<构建输入摘要>`。宿主根据项目入口及工具版本、源码与依赖提交、平台和适用的底图计算标签，在加锁前写入发布请求。runner、发布器、回执校验和恢复共用此标签及原对账机制。旧路径保留 `backend_deploy.py:image_tag` 的版本文件逻辑和前端 profile 标签。用无 `publish-version.txt` 的非 Maven 夹具验证新路径能走到镜像发布前校验。
- [ ] 扩展 `test_backend_deploy.py`、`test_backend_deploy_runner.py`、`test_deploy_control.py`。用隔离的非 Maven 服务脚本产出测试镜像，并验证同一接口能处理 Smart-Geo。覆盖依赖提交不符、镜像缺失、部署授权撤销和恢复已有部署回执。

## 验收与启用

### 工单编号验收

- [ ] 在仓库根目录运行 `python -B .agents/skills/zentao-autodelivery/scripts/verify.py`。预期 Python 与浏览器离线测试均通过。核对一张 `HNF-` 历史单能续接并回写、一张裸摘要新单能全链路流转、重复扫描后账本仍只有一条对应记录。

### 项目执行入口验收

- [ ] 首次跑新入口时使用测试工单、独立账本和已授权的隔离目标。先用现有海能发项目分别核对 E2E、前端镜像、Smart-Geo 镜像，再检查测试部署的镜像摘要、就绪副本和后端健康。跨端样例同时记录页面实际加载版本、后端部署版本及联调网关。
- [ ] 再用第二个测试项目接入只有一个独立前端仓库的工单。由仓库根 `AGENTS.md` 直接声明入口，用非 Node 服务启动并验收无需登录或工区的页面，再从该仓库的 Dockerfile 构建单应用镜像。同时验证一条非 Maven 后端镜像构建路径。两个项目共用相同宿主入口，按各自 `AGENTS.md` 和脚本执行。核对报告记录的文档、脚本版本、工单版本和实际产物。
- [ ] 验收通过后为指定项目的新单启用 `agents_v1`，保留旧入口配置直至对应在途工单处理完成。演练两种模式并行，以及切回后新旧在途工单仍能各自恢复。另行撤销测试目标授权，核对两种模式都会按当前授权停止外部发布。将正式启用与回退各自的工单编号、入口及结果写入验收记录。
