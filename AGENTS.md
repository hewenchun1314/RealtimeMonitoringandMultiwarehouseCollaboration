# AGENTS.md

本目录是禅道自动接单的调度工作区（解压包），本身不是 Git 仓库。业务代码在子目录的独立仓库里，这里的 `AGENTS.md` 只约束调度层：接入、配置、监测、派单与回写。

## 目录速查

| 路径 | 说明 |
| --- | --- |
| `AI接入指令.md` | 新电脑接入的 6 步指令，接入请求先读这一页 |
| `docs/配置与试单.md` | 工具检查、配置项、只读核验、启动监测的完整手册 |
| `docs/初始化指引.md` | 按角色补齐本机工具的安装指引 |
| `docs/流程/` | 按阶段拆分的流程文档：每阶段一个目录，`README.md` 为索引；改某阶段做法只动对应目录 |
| `.agents/zentao-project.json` | 当前项目的唯一配置来源（禅道范围、工作区、应用/服务、路由、交付） |
| `.agents/skills/zentao-autodelivery/SKILL.md` | 工单执行入口与阶段规则，已运行工单以它和实际账本为准 |
| `.agents/skills/zentao-autodelivery/references/` | 阶段、分支、后端、E2E、发布、账本命令等细则 |
| `setup-monitor.py` | 建基线、启停定时监测（`enable` / `status` / `pause`） |
| `初始化.cmd`、`bootstrap.sh` | 生成 `setup-report.txt` 的环境自检入口 |
| `templates/` | 其他项目接入时选用的配置模板（frontend / backend / fullstack） |
| `ai流程/` | 对外说明用的自动化流程文档，不参与执行 |
| `aggregation-platform-4/` | 前端基座仓库，进入前读其 `AGENTS.md` |
| `srv-workspace/` | 后端父仓库（子模块管理），进入前读其 `AGENTS.md` |
| `.local/` | 本机凭据、SQLite 账本、日志、看板，权限只给实际运行账号 |

## 开工顺序

收到接入请求时，按 `AI接入指令.md` 执行，不要跳步：

1. 读 `setup-report.txt` 和 `docs/初始化指引.md`，缺工具先补齐（Python 3.11+、Git、Codex CLI 必需）。
2. 核对 `.agents/zentao-project.json`：实例地址、项目/产品范围、接单账号、目标分支、研发路线。这些接入信息拿不到或不唯一时必须向用户确认并提供选项，不得从本机其他工具的配置或登录态（如 `~/.config/zentao/`、Git 凭据）自行推断后直接写入。`assigned_to_accounts` 为空或地址仍是 `.invalid` 时不得启用监测。
3. 完成只读核验：`monitor.py` 扫描、`worker.py probe`、`worker.py git-preflight`，并读回登录账号、项目 ID、产品 ID 和分页结果。
4. 只读核验通过后立即执行 `python -B setup-monitor.py enable`（属于初始化动作，不再单独征求确认），看到 `phase: ready` 才算就绪。
5. 就绪后交付提单方式；首单保留远端推送、部署和钉钉关闭。

配置中的 `workspaces` 路径相对 `.agents/` 解析。打包默认 `monitor.enabled: false`，初始化时由 `enable` 在基线通过后置为 `true`，扫描间隔由 `monitor.interval_minutes` 决定（当前 60 分钟），实际唤醒由系统用户级任务负责。

## 初始化时自动建监测

进入本工作区即视为发起接入或初始化，读完本节直接处理，不需要用户再下指令：

- 先查状态并告知用户：运行 `python -B setup-monitor.py status`，用一句话明确告诉用户定时任务当前是否在运行，至少给出任务名、`scheduler`、`phase`、基线项目 ID、最近扫描编号和日志路径。
- 按下表决定是否启动，只有未安装或已停止才自动执行 `enable`：

| 状态结果 | 告诉用户 | 动作 |
| --- | --- | --- |
| `scheduler: not_installed` | 定时任务尚未创建 | 前置通过后执行 `enable` |
| `scheduler: stopped` | 任务已创建但当前未运行 | 前置通过后执行 `enable` 重新启动 |
| `phase: starting` | 任务启动中 | 等待 `ready`，不重复注册 |
| `phase: ready` | 正在运行，附基线项目 ID 和最近扫描编号 | 不执行 `enable` |
| `phase: blocked` | 任务已存在但受阻，附具体原因 | 不执行 `enable`，按原因修复后重查 |

- 前置：工具就绪；配置无占位值（`assigned_to_accounts` 非空、`base_url` 不是 `.invalid`）；只读核验三项通过（`monitor.py` 扫描、`worker.py probe`、`worker.py git-preflight`）。
- 执行：`python -B setup-monitor.py enable`。它建立基线、把 `monitor.enabled` 置为 `true`、注册系统用户级任务并立即启动；重复执行会复用已确认的基线。
- 验收：输出 `phase: ready`、`scheduler: running`、基线项目 ID 和后台扫描编号。未就绪时按 `.local/monitor-setup/monitor.log` 和回执报告阻塞原因，不得把未就绪说成已启用。
- 前置不满足时停下来说明缺项，补齐后重跑；不要用假配置、跳过核验或伪造回执。
- 不创建 Codex 桌面定时任务；系统任务与桌面任务只能存在一个。暂停或迁移前先执行 `python -B setup-monitor.py pause`。

## 流程文档

流程文档在 `docs/流程/`，按阶段一目录管理，目录内 `README.md` 是该阶段索引：

- 只处理某个阶段时，先读该阶段目录的 `README.md`，需要细节再跟索引去子文档。
- 要改某个阶段的做法（例如换测试框架），只改该阶段目录内的「可改点」指向的配置或子文档，不要跨阶段改。
- 阶段文档再拆分时，在同一目录新增子文档，索引加一行；不要拆到别的阶段目录。
- 回执字段与账本协议以 `.agents/skills/zentao-autodelivery/references/` 为准，阶段文档只写做法和入口。

入口：[流程总索引](docs/流程/README.md)。阶段顺序为接单与派发、材料核对、拆分、设计与计划、分支准备、编码与候选提交、单元测试、代码审查、后端验收与联调、前端页面验收、合回、推送与发布、收尾与回写，异常与恢复横跨各阶段。

## 已运行工单

- 开工前先查 `.local/zentao-delivery-v2/workflow.sqlite3` 和 `.local/zentao-delivery-v2/status.html`，确认该工单已有阶段、会话和回执，不要重复领取或另起尝试。
- 阶段、派发、合回、回写按 `.agents/skills/zentao-autodelivery/SKILL.md` 及 `references/` 执行，材料用 `monitor.py --materials <marker>` 读取。
- 结果只以实际提交、端口状态、页面资源、服务版本和原单读回为准，不用推测替代证据。

## 两条执行通道

同一张工单只能走其中一条，不要交叉占用：

| 通道 | 入口 | 写回方式 | 适用 |
| --- | --- | --- | --- |
| 无人值守 | `zentao-autodelivery` + `monitor.py` | 监测进程自动写备注、传附件，执行 Agent 禁止向人提问 | 批量、低风险、可回滚的单子 |
| 人工确认 | `zentao-dev-task-flow` | 每次写禅道前先 `--dry-run` 出计划，用户明确同意后再 `--confirm` | 关键需求、跨系统改造、要交付客户材料、用户要求全程可见的工单 |

人工确认通道保留的原因：它提供的是无人值守通道刻意去掉的人工闸门（创建前置任务、开始、收尾各自单独确认）和更细的交付物打包（zip 附件 + 独立备注）。不要因为它与自动流程重叠就删除，也不要把它接进定时任务。

## 子仓库边界

- 进入 `aggregation-platform-4/`、`srv-workspace/` 前完整读取其 `AGENTS.md`，继承其中的目录范围、分支组合和 Git 操作规则；冲突时以更靠近目标仓库的规则为准。
- 前端基座与子应用共享 `.agents/`（软链接），改动其 skills/rules/memories 会影响全部子应用；后端父仓按需初始化子模块，禁止全量 `--recursive` 更新。
- 只改本次工单涉及的文件；不切换无关子模块分支、不改其 gitlink、不覆盖用户已有改动。

## 配置与凭据

- 禅道、Git、Harbor、Rancher 账号由本人在本机登录或写入 `.local/`，密码、令牌、kubeconfig 不进入对话、日志或提交。
- 初始化用到的实例地址、接单范围、接单账号、需求仓路径由用户提供并逐项确认；本机已有登录态只能用于核对连通性，不能当作接入信息直接采用。信息找不到、存在多个候选或与实际不符时停下来提问，不要自行猜测。
- 汇报只说检查状态和日志路径，例如登录是否通过、`phase`、基线项目 ID、后台扫描编号、`.local/zentao-delivery-v2/status.html`。
- 修改配置后重跑只读核验；已确认的基线在重跑 `enable` 时复用。

## Git 与交付

- 根目录不接受 Git 操作；每个业务仓库独立管理分支与提交。
- 默认关闭远端推送、部署、钉钉和页面验收；开启需用户明确授权并先核对目标分支、镜像与集群。
- 提交前运行 `git diff --check`，按受影响仓库的规范执行构建和测试；禁止强推和提交凭据。
