# 海能发地质工程一体化项目自动化研发建设进展

## 一、我们做了什么，有什么作用

我们搭建了一套以禅道为入口的 AI 研发流程。产品人员在禅道提需求或 Bug，AI 定时扫描并接单。对于需求，AI 评审需求、设计架构，再按范围完成前后端开发、代码审查、测试和部署。对于 Bug，AI 按原单描述核对复现条件，修复后复验，并将结果写回原单。

这套流程最大的作用是**减少研发中的等待，让产品更早拿到能试用的版本，并把试用反馈直接带入下一轮开发。**

```mermaid
---
config:
  flowchart:
    nodeSpacing: 24
    rankSpacing: 22
    padding: 10
---
flowchart LR
    accTitle: 从禅道提单到试用反馈的迭代循环
    REQUEST["产品提单<br/>需求或 Bug"]
    DEVELOPMENT["AI 连续推进<br/>接单、开发、独立验证"]
    RELEASE["交付测试版本<br/>产品可以开始试用"]
    FEEDBACK["产品试用<br/>核对结果并反馈"]
    REQUEST --> DEVELOPMENT --> RELEASE --> FEEDBACK
    FEEDBACK -.->|补需求或提 Bug| REQUEST

    classDef entry fill:#f1f5f9,stroke:#a5b6c9,color:#18344c
    classDef processing fill:#e6f2fc,stroke:#5992b9,color:#133e5b
    classDef release fill:#e9f5ef,stroke:#79ac99,color:#18584a
    class REQUEST,FEEDBACK entry
    class DEVELOPMENT processing
    class RELEASE release
```

- **研发可以连续推进。** 工单范围明确、执行环境就绪时，AI 可以 24 小时无人值守运行。开发完成后即可进入审查和测试，夜间和周末也能继续推进。
- **产品把精力集中在业务判断上。** 复用哪个组件、遵循哪项现有约定、补哪些测试，由 AI 在已确认的范围内处理。遇到需要产品决定的业务规则或验收口径时，集中列出待确认问题，其他已明确的任务继续推进。
- **产品可以用实际版本校准需求。** 首轮以实现本期需求的 **70%–80%** 为迭代目标，优先交付可操作、可验收的核心业务链路。部署到测试环境后，产品人员对照已完成和待完成的验收项试用。实际行为偏离已确认规则时提 Bug，需要补充或调整业务规则时提新需求。AI 从禅道接收反馈，继续迭代，直到产品验收完成。

## 二、整体流程

### 2.1 从提交到收尾

```mermaid
---
config:
  flowchart:
    nodeSpacing: 24
    rankSpacing: 26
    padding: 8
    wrappingWidth: 185
---
flowchart TD
    A["需求方提交需求或缺陷并指派"] --> B["系统定时扫描、排队、预检和接单"]
    B --> C{"工单类型"}
    C -->|需求| D["同步材料并提交禅道评审"]
    C -->|缺陷（Bug）| E["核对复现步骤、修改范围和验收条件"]
    D -->|通过并激活| F["拆分任务，确定责任端和验收条件"]
    D -->|评审或激活待确认| W["等待，满足条件后从原工单续接"]
    W --> F
    D -->|材料待补| U["提交有待明确的意见，核对评审结果"]
    U --> J["汇总本轮结果并释放名额"]
    E -->|范围和条件明确| G["按纯前端、纯后端或前后端路线执行"]
    E -->|关键信息缺失| J
    F --> G
    F -.-> T["并行建立禅道子任务"]
    G --> H["研发、独立验证及适用的推送和发布"]
    H --> J
    J --> K["禅道原单反馈、钉钉通知、看板留档"]
```

### 2.2 三条研发路线

```mermaid
---
config:
  flowchart:
    nodeSpacing: 24
    rankSpacing: 26
    padding: 8
    wrappingWidth: 185
---
flowchart TD
    A{"确认研发范围"} -->|纯前端| F["前端开发、单测与独立审查"]
    A -->|纯后端或前后端| B["后端开发、单测、独立审查与服务验收"]
    B --> C["后端合入、推送及适用的部署"]
    C -->|纯后端| Z["工单收尾"]
    C -->|前后端| D["核对接口、联调环境和运行版本"]
    D -->|交接就绪| F
    D -->|交接受阻| E["记录受阻任务，继续可独立执行的前端工作"]
    E -->|有可执行任务| F
    E -->|无可执行任务| Z
    F --> H["前端合入目标分支"]
    H --> I["对合入版本做页面验收，跨端按需联合验收"]
    I --> J["按准入条件执行推送和发布"]
    J --> Z
```

### 2.3 Agent 协作与职责

```mermaid
flowchart TD
    M["项目监测会话 · 扫描、排队、领取"] --> W["Windows 工单启动器 · 启动或恢复会话"]
    W --> A["主工单 Agent · 派发、核验证据、合回、收尾"]
    A -->|需求| R["需求评审 Agent · 核对材料"]
    R --> V["启动器 · 提交并核对禅道评审"]
    V -->|通过并激活| S["拆分 Agent · 确定路线、任务和验收条件"]
    S --> D{"主工单 Agent · 按范围派发"}
    A -->|适用简化流程的缺陷| D
    D -->|含后端| BD["后端开发 Agent · 设计、实现、构建和单测"]
    BD --> BT["后端测试 Agent · 独立审查和服务验收"]
    BT --> B["主工单 Agent 合回 · 启动器推送及适用部署"]
    B -->|跨端，核验交接| FD
    D -->|纯前端| FD["前端开发 Agent · 设计、实现和单测"]
    FD --> FT["前端测试 Agent · 独立代码审查"]
    FT --> F["主工单 Agent · 合入目标分支"]
    F --> E["前端测试 Agent · 页面及适用的联合验收"]
    E --> P["启动器按配置推送 · 前端部署 Agent 按配置发布"]
    P --> Z["主工单 Agent · 汇总结果，登记回写和通知"]
    B -->|纯后端| Z
    V -->|材料待补| Z
    BT -.->|主工单 Agent 派发返工| BD
    E -.->|主工单 Agent 按归属派发返工| D
```

## 三、项目支持哪些配置

每个项目通过 `.agents/zentao-project.json` 配置接哪些工单、去哪几个仓库开发、如何验收，以及代码和镜像发布到哪里。

```mermaid
---
config:
  flowchart:
    nodeSpacing: 20
    rankSpacing: 26
    padding: 12
    wrappingWidth: 220
---
flowchart TD
    accTitle: 项目接单、开发与交付配置总览
    PROJECT["每个项目单独配置"]
    INTAKE["接哪些工单<br/>项目或产品 · 接单人 · 状态<br/>扫描频率 · 并发数量"]
    WORK["去哪开发<br/>需求仓 · 前端仓 · 后端仓<br/>研发路线 · 目标分支"]
    DELIVERY["怎么验收和交付<br/>验收方式 · 超时与重试<br/>推送 · 部署 · 钉钉通知"]
    PROJECT --> INTAKE
    PROJECT --> WORK
    PROJECT --> DELIVERY

    classDef project fill:#173b56,stroke:#173b56,color:#ffffff
    classDef intake fill:#f1f5f9,stroke:#a5b6c9,color:#18344c
    classDef work fill:#e6f2fc,stroke:#5992b9,color:#133e5b
    classDef delivery fill:#e9f5ef,stroke:#79ac99,color:#18584a
    class PROJECT project
    class INTAKE intake
    class WORK work
    class DELIVERY delivery
```

| 配置项                   | 可以设置什么                                                                                                 | 在哪里配                                                                   |
| ------------------------ | ------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------- |
| 接哪些单                 | 禅道实例、项目或产品范围、接单账号，以及 Story 和 Bug 各自可接收的状态。                                     | `zentao`                                                                   |
| 多久扫描、同时处理几张   | 开关新单监测、常驻模式的扫描间隔、同时执行的工单数。使用 Codex 定时任务时，在定时任务里设置触发频率。        | `monitor`、`development.max_concurrent_items`                              |
| 走哪条研发路线           | 可限定纯前端或纯后端，也可同时开放纯前端、纯后端和跨端三条路线。支持设置各阶段超时和重试次数。               | `development`                                                              |
| 怎么准备需求和 Bug       | 是否在评审前同步需求仓库，以及是否启用 Bug 简化接单。                                                        | `runtime.sync_requirement_before_review`、`runtime.streamlined_bug_intake` |
| 去哪些仓库开发           | 需求、前端和后端的工作区，各应用或服务的目标分支，后端的构建、单测、启动及验收命令，以及上游依赖和读写范围。 | `workspaces`、`development`、`backend_dependencies`                        |
| 是否推送或部署           | 是否 Git 推送、是否发布前端镜像、哪些后端服务启用部署，以及镜像仓库和部署目标。                              | `runtime.git_push_enabled`、`development`                                  |
| 是否通知、用什么权限运行 | 是否在首次开工和每轮收尾发钉钉通知，以及运行权限和可写仓库范围。                                             | `notifications`、`runtime`                                                 |

工单领取时保存配置快照。可以从当前配置文件核对具体项目、仓库和环境。 [项目配置](../.agents/zentao-project.json)

<details>
<summary>查看项目配置文件截图</summary>

![禅道自动接单项目配置](access/zentao-project-config.png)

</details>

## 四、查看进度与证据

**业务作用**　让项目负责人随时查看排队、实际开工和阻断位置，交付后也能按同一工单追到验收内容、运行版本及外部回执，便于交接和复核。在执行机器上打开 `.local/zentao-delivery/status.html`。页面每 30 秒重新加载最近生成的账本快照。「等待禅道评审」展示待对账、待激活或待续接工单。展开「拆分任务」可看逐项研发判定、禅道 Task 实际状态和最近同步结果。

[进度页实现](../.agents/skills/zentao-autodelivery/scripts/status_board.py) · [账本结构](../.agents/skills/zentao-autodelivery/scripts/ledger.py)

#### 看板截图

需求 #34 展示已领取状态。需求 #35 的三张截图依次展示编码、单元测试和代码评审，当前步骤栏会显示该步骤的尝试次数。

![需求 #34 已领取](access/zentao-progress-claimed.png)

![需求 #35 正在编码，第 2 次尝试](access/zentao-progress-coding.png)

![需求 #35 正在进行单元测试，第 1 次尝试](access/zentao-progress-unit-test.png)

![需求 #35 正在进行 Code Review，第 2 次尝试](access/zentao-progress-code-review.png)

历史快照展示执行中、排队中和已收尾的数量，以及工单明细。 [打开历史看板文档版](zentao-history-status.html)

![历史工单看板总览](access/zentao-progress-history.png)

## 五、快速接入

接入包内带了禅道扫描、派单、研发和回写脚本，以及项目配置模板。同项目的同事可以复用包内的仓库映射，其他项目可在 `templates/` 里选择纯前端、纯后端或前后端模板。业务仓库使用自己的 Git 账号检出。 [下载禅道自动接单接入包](access/zentao-quickstart-2022a14-scheduled.zip)

```mermaid
---
config:
  flowchart:
    nodeSpacing: 20
    rankSpacing: 22
    padding: 10
---
flowchart LR
    accTitle: 禅道自动接单快速接入
    CHECK["解压并检查<br/>生成 setup-report.txt"]
    CONFIG["AI 补齐环境与配置<br/>接入人按需登录和授权"]
    MONITOR["AI 启动后台监测<br/>确认扫描回执和 ready"]
    TRIAL["提交测试首单<br/>核对看板和禅道回写"]
    CHECK --> CONFIG --> MONITOR --> TRIAL

    classDef entry fill:#f1f5f9,stroke:#a5b6c9,color:#18344c
    classDef assisted fill:#e6f2fc,stroke:#5992b9,color:#133e5b
    classDef complete fill:#e9f5ef,stroke:#79ac99,color:#18584a
    class CHECK entry
    class CONFIG,MONITOR assisted
    class TRIAL complete
```

1. **解压并生成检查报告。** Windows 双击 `初始化.cmd`，Linux 或 macOS 在解压目录运行 `bash bootstrap.sh`。也可以让能使用本机终端的 AI 运行初始化。初始化只检查工具并生成 `setup-report.txt`。
2. **让 AI 补齐环境并配置项目。** 用能使用本机终端的 AI 工具打开解压目录。如果新电脑还没有这样的工具，先安装一个。AI 根据报告补齐缺少的 Python 3.11+、Git、Codex CLI 和项目依赖，安装后重新检查。接入人提供禅道实例、项目或产品、接单人、业务仓库和目标分支。遇到安装权限确认、扫码登录或凭据录入时，由接入人在本机完成。

   > 请读取本目录的 `setup-report.txt` 和《AI接入指令.md》，补齐缺少的工具并复检，配置项目和验证登录，在确认的禅道范围建立基线，启动后台监测并核对实际扫描回执。就绪后告诉我首单应该提到哪个项目、指派给谁、用什么状态。

3. **确认监测就绪，再提交试单。** AI 完成只读核验后，在解压目录运行 `python -B setup-monitor.py enable`。它先登记历史工单作为基线，再用本机系统调度启动后台监测。看到 `phase: ready` 并核对后台扫描回执后，在测试项目提交一张符合指派人和状态配置的新需求或 Bug。首单保持远端推送、部署和钉钉关闭。

试单后打开解压目录里的 `.local/zentao-delivery-v2/status.html`，核对工单是否被领取、推进到哪个步骤，再回原禅道工单查看阶段备注和收尾结果。后台状态可用 `python -B setup-monitor.py status` 查看。具体配置和排查方法见包内的《配置与试单》。

## 六、禅道自动化交付案例

### 6.1 需求 #40 · REQ-035 解释结论管理

2026 年 11 月 22 日，系统领取这张前后端需求。本期范围包括解释结论查询、详情与合并、曲线计算、导出和删除，拆分为 16 项研发任务。

- **后端通过隔离验收。** Smart-Geo 的 7 项任务通过接口和数据验证，代码合回本机目标分支。正式跨端交接依赖测试环境发布，自动发布连续四次在 Maven 打包阶段失败。
- **前端继续完成独立任务。** 分页和跨页选择、曲线映射、删除确认共通过 15 条隔离验收准则。前端完成合回和测试环境发布，Rancher 运行镜像与 Harbor 镜像摘要一致。
- **本轮以「待验证」收尾。** 16 项任务关闭 3 项，13 项等待。禅道读回确认 22 条备注和 1 份阻断附件。后续补获同一后端版本的手动部署回执，正式跨端联调和真实登录态页面验收仍待完成。 [需求 #40 完整交付复盘](access/需求复盘.md)

### 6.2 Bug #19 · 测井解释剖面图未选井时重复提示

2026 年 11 月 29 日，系统接单后发现，目标分支的基线提交 `4e5cc498` 已包含修复。本轮复用该提交，通过旧版本对照、独立审查、真实页面验收和部署核验确认修复可交付。

- **对照旧版本，验证修复。** 父版本复现了未选井时的重复标题，候选版本通过 14 项中英文组件渲染检查。浏览器在指定工区完成 15 步验收，清空实际选井后，重复标题消失，空状态图标和操作说明正常显示。
- **核对版本并发布。** 核实浏览器实际加载的资源版本、Git 远端提交以及 Rancher 运行的镜像摘要。从材料评审开始到部署核验通过约 25 分 35 秒，9 个研发阶段均通过。
- **本轮以「已交付」收尾。** 账本记录交付成功，禅道确认 9 条阶段备注和 1 条最终备注，最终回执编号为 `5431`。复盘记录的最后一次扫描中，禅道原 Bug 状态为「激活」。 [Bug #19 完整交付复盘](access/禅道缺陷19交付复盘.md)

## 七、产品：需求文档

### 7.1 产品怎么通过 AI 提需求和 Bug

在需求仓库 `req-demo` 里直接和 AI 对话。**产品说明业务目标、决定取舍，AI 负责追问、写材料和提交禅道。**

```mermaid
---
config:
  flowchart:
    nodeSpacing: 26
    rankSpacing: 24
    padding: 10
---
flowchart TD
    accTitle: 产品通过 AI 提需求和 Bug
    START["在 req-demo 和 AI 对话"]
    START -->|提需求| IDEA["说明业务场景、目标和范围"]
    START -->|提 Bug| ISSUE["说明复现步骤、实际和预期"]
    IDEA --> DOCS["AI 澄清业务规则<br/>整理需求材料"]
    ISSUE --> EVIDENCE["AI 核对复现条件<br/>整理缺陷描述和证据"]
    DOCS --> STORY["AI 创建并指派 Story"]
    EVIDENCE --> BUG["AI 创建并指派 Bug"]
    STORY --> RESULT["产品收到禅道单号和链接"]
    BUG --> RESULT

    classDef entry fill:#f1f5f9,stroke:#a5b6c9,color:#18344c
    classDef assisted fill:#e6f2fc,stroke:#5992b9,color:#133e5b
    classDef complete fill:#e9f5ef,stroke:#79ac99,color:#18584a
    class START,IDEA,ISSUE entry
    class DOCS,EVIDENCE,STORY,BUG assisted
    class RESULT complete
```

#### 提需求

> 我想在测井图里增加图片道，让用户按深度查看岩心扫描图。先帮我记录需求，看看还有哪些规则要确认。

1. **先记录意图。** AI 查找已有需求和公共规则，再新建或更新 `intent.md`，写明使用场景、目标和本期范围。
2. **生成规格前澄清。** AI 主动找出会影响实现或验收的缺口，例如删除图片道时历史图片是否保留。产品确认后，AI 把规则写入 `spec.md`，把确认结论写入 `record.md`。
3. **提交前复核。** 当产品说「帮我提到禅道」时，AI 复用已确认的结论，追问仍缺的关键条件。材料齐备后，AI 同步并核对 Git 版本，按项目和指派人创建 Story。

<details>
<summary>禅道需求示例 · REQ-035 解释结论管理</summary>

![REQ-035 解释结论管理](access/req-035-zentao-story.png)

</details>

#### 提 Bug

> 在测井解释剖面图选一口井再清空，页面会显示两处选井提示，预期只显示一处。帮我提个 Bug。

把**页面入口、复现步骤、实际结果、预期结果**告诉 AI，有截图、录屏或报错时一并提供。AI 会核对已有规则，按需追问版本、工区、样本或复现频率，再按项目和指派人创建 Bug。

<details>
<summary>禅道 Bug 示例 · 曲线校验详情页显示多余的图表刷新图标</summary>

![曲线校验详情页显示多余的图表刷新图标](access/zentao-bug-7-curve-validation.png)

</details>

### 7.2 需求仓库建设

产品可以请 AI 整理原始需求，也可以直接指定禅道项目和指派人，请 AI 建单。仓库里的模板、公共规则、`AGENTS.md` 和本地 Skill 让 AI 知道该查哪些资料、怎么写文件、什么时候提交禅道。

#### 7.2.1 文档模板

每条独立需求使用一个稳定的 `REQ-编号-简称` 目录。AI 从索引查已有需求，修改同一条需求时沿用原目录，按 `templates/` 中的模板维护材料。 [需求仓库说明](../req-demo/README.md) · [需求索引](../req-demo/requirements/index.md)

| 材料 | 记录什么 |
| --- | --- |
| `intent.md` | 说明谁遇到了什么问题、入口在哪里、本期目标和研发范围。链接对应规格和附件。 |
| `spec.md` | 记录业务规则、交互、数据口径、权限和异常，用 `AC-xxx` 编号写验收条件。 |
| `record.md` | 留下版本、确认结论、变更原因和关联禅道编号。 |
| `assets/` | 保存原型、截图和后端对接等附件。 |

<details>
<summary>查看需求目录示例 · REQ-006 测井图片道</summary>

![REQ-006 测井图片道需求目录截图](access/req-006-requirements-tree.png)

</details>

#### 7.2.2 公共规则

`context/` 维护产品背景、术语、共用业务规则和《AI 开发交付规范》。交给研发时带上本次适用的规范版本。 [AI 开发交付规范](../req-demo/context/AI开发交付规范.md)

#### 7.2.3 `AGENTS.md`

- **建档。** 先查索引，再分配编号，建立 `intent.md` 和 `record.md`，按需补充规格和附件。
- **修订。** 记录用户原话、核实事实、AI 建议和待确认项。范围、行为、规则、数据口径或验收标准有实质变化时增加修订号。
- **交接。** 固定需求和公共规范版本，关联开发仓库和已有计划，核对编号、链接和确认依据。Git 提交、推送和禅道写入按实际授权执行。 [需求仓库 AGENTS.md](../req-demo/AGENTS.md) · [需求状态与修订规则](../req-demo/README.md#状态与修订)

#### 7.2.4 两个本地 Skill

| Skill | 什么时候用 | AI 会做什么 |
| --- | --- | --- |
| `requirement-clarification` 需求编写与澄清 | 提出新需求、修改已有需求、生成规格或准备提交 Story | 复用已知答案，找出影响范围、规则和验收的缺口，记录确认和未决事项。 [需求澄清 Skill](../req-demo/.agents/skills/requirement-clarification/SKILL.md) |
| `zentao-work-item-create` 禅道建单与材料留痕 | 产品明确要求提交 Story、Bug 或 Task | 核对项目和指派人。Story 核对需求目录和 Git 提交，Bug 核对复现和证据。提交后读回单号和回执。 [禅道建单 Skill](../req-demo/.agents/skills/zentao-work-item-create/SKILL.md) |

## 八、开发：给 AI 加上手脚

**开发团队一边交付业务需求，一边把做需求、修 Bug 过程中反复用到的能力和遇到的问题沉淀下来，让这套 AI 无人值守流程逐步成为公司项目的研发基础设施**。

```mermaid
---
config:
  flowchart:
    nodeSpacing: 20
    rankSpacing: 26
    padding: 12
    wrappingWidth: 220
---
flowchart TD
    accTitle: 公司研发基础设施如何支撑一张工单
    ITEM["禅道工单<br/>例如调整曲线校验详情页"]
    GUIDE["读项目 AGENTS.md<br/>确认开发规则和验证方式"]
    COMPONENTS["查公司组件库索引<br/>找可复用的交互和图表"]
    KNOWLEDGE["查公司知识库<br/>定位现有页面、源码和接口"]
    MORE["更多研发基础能力<br/>测试数据、联调环境<br/>发布脚本、排障手册等"]
    VERIFY["按项目规范实现并验证"]
    ITEM --> GUIDE
    ITEM --> COMPONENTS
    ITEM --> KNOWLEDGE
    ITEM -.-> MORE
    GUIDE --> VERIFY
    COMPONENTS --> VERIFY
    KNOWLEDGE --> VERIFY
    MORE -.-> VERIFY

    classDef entry fill:#173b56,stroke:#173b56,color:#ffffff
    classDef resource fill:#e6f2fc,stroke:#5992b9,color:#133e5b
    classDef complete fill:#e9f5ef,stroke:#79ac99,color:#18584a
    classDef extensible fill:#f8fafc,stroke:#8799ab,stroke-dasharray:4 3,color:#40576a
    class ITEM entry
    class GUIDE,COMPONENTS,KNOWLEDGE resource
    class MORE extensible
    class VERIFY complete
```

### 8.1 **`AGENTS.md`**

- **必备的项目级 `AGENTS.md`。** 开发仓库根目录必须包含这份文件，说明仓库负责什么、代码从哪里进入、项目怎样运行，以及 AI 开发和验证时要遵守哪些规则。
- **可选的菜单级说明。** 可在对应菜单的代码目录按需补充菜单级 `AGENTS.md` 或其他 Markdown 说明，记录该菜单的页面和代码入口、业务规则、复用组件与接口、改动影响范围及验证方法。

以聚合平台的项目级 `AGENTS.md` 为例，仓库说明应覆盖以下内容。 [聚合平台 AGENTS.md](../../doc-push-product/aggregation-platform-4/AGENTS.md)

- **项目结构和子应用入口。** 说明基座和各子应用的职责、主要目录，以及页面从哪里进入。
- **构建、启动和联调。** 提供常用命令、网关配置、联调环境和版本核对方法。
- **技术栈和代码规范。** 说明 Vue、TypeScript、样式和国际化约定，以及微前端通信和生命周期。
- **提交前检查和测试。** 写清格式检查、静态检查、类型检查和构建命令，以及实际页面怎么验证。
- **Git、发布和安全。** 说明分支和提交规范、操作授权、发布入口和敏感信息处理规则。
- **Skill 和排查经验。** 说明复杂改动什么时候走 OpenSpec，以及遇到白屏、登录或构建问题时去哪里查。

前端工单先读基座 `AGENTS.md`，再读涉及的子应用和菜单说明。后端工单先读父工作区说明，再读所选服务的指引。无人值守工单按本单配置和授权确定实际分支及部署目标。 [工单执行入口](../.agents/skills/zentao-autodelivery/SKILL.md)

### 8.2 公司组件库

建设公司级组件库，把多个项目反复用到的基础交互、常见图形和页面状态维护成可复用的组件。项目开发时可以沿用同一套交互约定，组件修复和改进也能随版本供其他项目使用。

| 组件类别 | 建设内容                                                                                     |
| -------- | -------------------------------------------------------------------------------------------- |
| 基础交互 | 弹窗、二次确认、表格、分页、气泡浮层（Popover）、进度条。                                    |
| 常见图形 | 曲线图、交汇图、箱线图、频率分布图。                                                         |
| 页面状态 | 加载中、请求成功但无数据、无权限、服务失败。为各状态说明触发条件、显示内容及适用的后续操作。 |

在需求仓库建立组件库索引。AI 读到需求后，先按业务场景查索引，再核对现有组件能否覆盖本期交互、数据和状态要求。能覆盖的，按文档接入并在实际页面验证。遇到缺口时，记录组件已有能力和本期差距，再判断由项目扩展还是补入公司组件库，让后续项目能复用。

### 8.3 知识库

AI 可以按业务名称、菜单路径或工单原话检索现有功能、组件和接口，找到对应仓库、源码位置、使用说明和真实页面。

- **登记前端业务能力。** 记录功能名称、常用别名、菜单路径、所属应用、源码入口和关联接口。AI 拿到「曲线校验详情」这样的工单原话，就能顺着记录定位对应页面，参考已验证的同类实现，复用已有组件、接口调用和交互。
- **登记后端接口。** 按业务能力记录已有接口、用途和所属服务，写清请求方法与路径、请求参数、响应示例、权限、错误码和适用版本，并关联 OpenAPI 文档或源码入口。AI 可以按工单场景查到可用接口，核对目标版本后复用，也能定位需要新增或调整的接口。
- **登记组件和样式规范。** 将表格、分页、弹窗、图表容器，以及交汇图、曲线图、箱线图和频率分布图等组件纳入知识库。每个组件记录包名或源码入口、兼容版本、参数与事件、适用场景、最小可运行示例和实际使用页面。主题、字号、间距等样式规则链接到 `design.md` 的对应章节。
- **记录微前端接入方式。** 标明哪些页面可以嵌入其他应用、由哪个宿主承载、路由或页面地址怎么配置，以及如何传递登录态、工区和所需参数。提供一个已接入的页面作为参考。
- **按应用配置可用能力。** 建议在「应用接入」中按应用设置可检索的知识空间、允许与排除的范围（白名单和黑名单）、可见的功能与组件，以及可调用的 MCP 工具。多个应用可以共用同一份知识，各自按权限检索，减少重复建库和维护。接入页可提供 MCP 配置和一条自检问题，帮助新应用确认自己能查到哪些内容。

## 九、无人值守流程的实现机制

**当前无人值守主流程集中在项目内的 `zentao-autodelivery` Skill。** 这个 Skill 把 AI 的执行规则和实际运行的 Python 脚本放在同一目录。 `SKILL.md` 和 `references/` 说明如何处理工单、验收和提交证据， `scripts/` 负责扫描、派单、推进阶段和回写。 [Skill 入口](../.agents/skills/zentao-autodelivery/SKILL.md)

1. **定时任务启动监测。** 定时任务运行 Skill 里的 `monitor.py`。脚本读禅道 Story 和 Bug，按项目配置筛选、排队和领取，有空闲名额时启动工单执行器。
2. **工单执行器启动 AI。** `worker.py` 通过 Codex CLI 为每张工单创建并绑定一个会话。这个会话按启动提示读取 `SKILL.md`，根据当前步骤组织材料检查、拆分、开发和独立验证。Git、浏览器验收及发布等操作按阶段交给宿主脚本执行。
3. **流程按账本推进。** AI 通过 `workflow.py` 领取步骤和提交证据。脚本用同一份 SQLite 账本保存工单的配置快照、会话、阶段和结果，核对回执后才推进。监测器从账本取待回写记录并刷新看板。

接单范围、业务仓库和交付开关写在 `.agents/zentao-project.json`。禅道登录和接口调用复用 `zentao-dev-task-flow` 中的客户端。 [项目配置](../.agents/zentao-project.json) · [禅道客户端接入](../.agents/skills/zentao-autodelivery/scripts/task_remote.py)

```mermaid
---
config:
  flowchart:
    nodeSpacing: 24
    rankSpacing: 32
    padding: 12
    wrappingWidth: 245
---
flowchart TD
    TIMER["Codex 定时任务或系统调度"] --> MONITOR
    SOURCE["禅道原单 · 需求和 Bug"] -->|分页读取与复核| MONITOR
    MONITOR["Skill 的监测入口<br/>monitor.py"] -->|领取后派单| WORKER["工单执行器 · worker.py<br/>创建或续接 Codex 会话"]
    MONITOR -->|登记队列和领取结果| STORE[("SQLite 工单账本<br/>workflow.py 登记和核验<br/>队列、会话、步骤、回执")]
    RULES["zentao-autodelivery<br/>SKILL.md 与阶段指引"] -.->|会话读取规则| WORKER
    WORKER <-->|领取步骤 · 提交结果| STORE
    WORKER <-->|按阶段执行并核验| HOST["宿主执行器<br/>Git、浏览器验收、部署"]
    STORE --> BOARD["本地看板<br/>进度、拆分任务、待回写"]
    STORE --> BACK["禅道回写<br/>备注和附件写回原单并读回"]
    STORE --> DING["钉钉通知<br/>按配置发送开工与收尾结果"]

    classDef entry fill:#f1f5f9,stroke:#a5b6c9,color:#18344c
    classDef process fill:#e6f2fc,stroke:#5992b9,color:#133e5b
    classDef ledger fill:#173b56,stroke:#173b56,color:#ffffff
    classDef outcome fill:#e9f5ef,stroke:#79ac99,color:#18584a
    class TIMER,SOURCE,RULES entry
    class MONITOR,WORKER,HOST process
    class STORE ledger
    class BOARD,BACK,DING outcome
```

中途重启后，执行器根据账本恢复原会话和当前步骤。阶段失败时，流程按本次回执决定重试、返工或收尾。 [阶段处理](../.agents/skills/zentao-autodelivery/scripts/execution.py) · [工单执行器](../.agents/skills/zentao-autodelivery/scripts/worker.py)

### 9.1 禅道扫描与领取

Codex 按定时接单指令在项目根目录运行以下命令。 `--once` 执行一轮扫描、派单和待回写处理，工单由启动的独立进程继续执行。采用系统调度时，可以用同一入口的 `--watch` 常驻监测，完整扫描间隔取项目配置。 [定时接单指令](禅道定时接单指令.md) · [监测入口](../.agents/skills/zentao-autodelivery/scripts/monitor.py)

```text
python -B .agents/skills/zentao-autodelivery/scripts/monitor.py --once
```

首次完整扫描登记已有工单作为基线，后续完整扫描发现符合条件的新单才入队。分页未读全时保留原队列，等下次完整扫描再领取新单。

### 9.2 禅道需求和 Bug 排队

1. **扫描入队。** `monitor.py` 从禅道列表读取需求和 Bug 的优先级，把符合条件的新工单写入同一个 SQLite 队列。每条工单首次登记时获得一个顺序号。 [优先级读取](../.agents/skills/zentao-autodelivery/scripts/monitor_intake.py#L34) · [工单入库](../.agents/skills/zentao-autodelivery/scripts/claim.py#L82)
2. **选择队首。** 优先级数字越小越先处理，例如优先级 1 排在优先级 2 前。未设置优先级的排在最后，同优先级按首次入队的顺序号从小到大领取。 [队列排序](../.agents/skills/zentao-autodelivery/scripts/claim.py#L17)
3. **复核并领取。** 有空闲执行名额时，脚本重新读取队首原单，确认归属、指派人和状态仍符合条件，再用 SQLite 事务预占名额并派单，避免同一张单被重复领取。 [领取入口](../.agents/skills/zentao-autodelivery/scripts/dispatch_monitor.py#L24)

**按禅道提交时间排序的目标。** 扫描时需要把禅道原单的提交时间一并存入账本。队列仍先比优先级，同优先级再按提交时间从早到晚排，提交时间相同时用入队顺序号确定先后。

### 9.3 需求评审

**先核对材料，再判断怎么做。** 宿主同步需求仓库并返回实际 Git 提交。AI 在该版本核对 `intent.md` 和关键材料，材料齐全的需求可以进入本地拆分，包括禅道状态为「评审中」的需求。技术可行性在拆分和设计时结合目标仓库的源码、接口和测试环境核对三件事。 [材料评审规则](../.agents/skills/zentao-autodelivery/references/stages.md#需求材料同步与本地评审)

1. **现有能力能用到什么程度。** 查目标页面、组件和服务的实际实现，确认哪些功能已经具备、哪些可以复用、哪些需要新增。可以先从知识库找入口，再回到目标仓库核实。
2. **改动需要谁配合。** 判断影响哪些前端应用、后端服务和接口，核对接口是否支持要求的数据和权限，以及必需依赖、测试账号或数据是否具备。
3. **结果能不能验证。** 对照验收标准确认从哪个页面或接口进入、用什么数据验证、要看到什么结果。对无法确认的条件，记录缺什么、影响哪些验收项。

**把结论和依据登记到本轮步骤。** 监测器将阶段结果以备注写回原需求。确认缺少需求文件或关键材料待澄清时，以「待补材料」收尾。进入拆分后，局部依赖缺失时记录影响范围，继续推进可独立完成的任务。

### 9.4 工单账本与 Agent 调度

每张工单有稳定的内部标识。启动器先创建就绪会话，从真实回执取到会话 ID，写入账本绑定后再正式开工。中断恢复时，启动器沿原工单会话继续，并核对原阶段、运行记录和已有回执，避免重复开工。

主会话用 `workflow.py record` 领取当前步骤，读取账本给出的执行角色、可做任务和截止时间。执行后用同一入口提交本次尝试的结果及证据。脚本核对会话、尝试编号和版本等凭据后，返回下一步或重试、返工、收尾的决定。 [账本命令](../.agents/skills/zentao-autodelivery/references/workflow-cli.md)

### 9.5 Code Review 怎么实现

前端和后端都在各自的编码、单测之后进入 Code Review。主工单会话把审查交给对应的**测试 Agent**，由它独立检查开发 Agent 提交的改动。 [阶段角色](../.agents/skills/zentao-autodelivery/scripts/route_execution.py#L343) · [审查规则](../.agents/skills/zentao-autodelivery/references/stages.md#代码审查)

1. **逐仓核对版本并审查差异。** 测试 Agent 从工单记录找到每个仓库的基线和候选提交，确认候选和单测对应同一版本。用 `git diff <基线提交> <候选提交>` 看本次改动，结合工单要求、验收标准和仓库规范检查实现。
2. **记录问题和依据。** 审查结果写明覆盖的仓库和提交。发现问题时，记录文件位置、严重程度、影响及可核对的依据。测试 Agent 将结论交给主工单会话，随阶段回执登记审查版本和证据。 [代码审查说明](../.agents/skills/zentao-autodelivery/references/stages.md#代码审查)
3. **账本核验后推进。** 登记通过时，账本核对回执是否覆盖当前候选提交及全部目标仓库，并检查工作树实际版本、已跟踪文件和暂存区。核验通过后，后端进入服务验收，当前前端路线进入合回，再做页面验收。 [版本和证据校验](../.agents/skills/zentao-autodelivery/scripts/route_evidence.py#L505) · [阶段顺序](../.agents/skills/zentao-autodelivery/scripts/delivery_scope.py#L27)
4. **需要修复就用新版本复审。** 审查发现确需修改的代码问题时，主会话将本次审查记为失败并标记需要返工。账本安排同一端修复、提交新的候选版本、重跑单测，最后由测试 Agent 对新版本复审。 [返工顺序](../.agents/skills/zentao-autodelivery/scripts/route_execution.py#L291)

例如 Bug #19 接单时，基线已经包含修复。测试 Agent 对照该提交与父版本的差异，找到修复重复选井提示的组件改动，并复核旧版本能复现、候选版本通过组件测试的记录。真实页面行为随后由浏览器验收核实。 [Bug #19 交付复盘](access/禅道缺陷19交付复盘.md)

### 9.6 Git、验收和部署执行

- **Git。** 宿主按项目配置和本单快照准备独立工作树。开发 Agent 在工作树修改、构建和测试，统一 Git 入口执行候选提交和合回，逐仓保存实际提交号。推送后读回远端分支，确认对应版本。 [Git 工作树与合回](../.agents/skills/zentao-autodelivery/references/branches.md)
- **验收。** 后端按服务配置启动候选版本并调用实际接口。前端当前在合回后用 Playwright 执行页面场景，宿主从待验提交启动隔离环境，再核对浏览器实际加载的资源。逐项记录通过、失败或受阻，以及对应的验收版本。 [后端验收](../.agents/skills/zentao-autodelivery/references/backend.md) · [前端 E2E](../.agents/skills/zentao-autodelivery/references/e2e.md)
- **部署。** 按工单配置和授权用核验过的合回版本构建镜像，推送到镜像仓库。对配置了 Rancher 部署的目标，更新后核对就绪实例运行的镜像摘要和适用的服务健康检查。 [部署与版本核验](../.agents/skills/zentao-autodelivery/references/backend.md#后端自动部署)

### 9.7 原单回写与进度跟踪

阶段结果和收尾结论先写本地账本，再进入持久化待回写队列。监测器将备注和适用附件写回原 Story 或 Bug，并从原单读回核对。发送结果不明时，先对照原单和操作回执，避免重复写入。启用钉钉通知时，首次实际开工和每轮收尾会登记待发通知。 [原单回写实现](../.agents/skills/zentao-autodelivery/scripts/outbox.py) · [钉钉通知实现](../.agents/skills/zentao-autodelivery/scripts/dingtalk_notify.py)

当前账本位于 `.local/zentao-delivery-v2/workflow.sqlite3`，进度页 `status.html` 由同一账本生成。每张单的派发日志、阶段产物和测试及发布回执保存在 `items/<工单标识>/`，可以从禅道原单追到本轮实际执行证据。 [运行记录](../README.md#运行记录)
