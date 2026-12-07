# REQ-045 水平主应力计算实施计划

> 后端 Java 变更由指定实现者执行，前端与跨端验证由主代理负责。验证范围按工作区规范限定到受影响模块。

**目标**　在现有水平主应力页交付三模型计算、共同 MD 井段校验和正式双成果回读。

**架构**　沿用 `/horizontal-stress/trigger` 和现有任务中心。Smart-Geo 解析冻结输入、对齐样点并处理成果版本，tet-smart-log 负责当前井候选、模型表单、冲突反馈和剖面。

**当前页面流程**　按最新确认，水平主应力采用与泥质含量一致的计算入口。点击「计算」后先请求 `/config/save`，再请求 `/trigger`；收到成功通知后回读成对成果并更新默认模板。遇到同名覆盖时使用已保存的配置重提任务。

**技术栈**　Spring Boot、Java、Maven、Vue 3、Pinia、TypeScript。

## 1. 后端模型与输入

- [x] 在 `HorizontalStressCalcConfig`、`HorizontalStressCalcConverter`、`HorizontalStressScriptRenderer` 接入三模型。省略方法时沿用现有组合弹簧。用 `HorizontalStressCurveCalcControllerTest` 和 `HorizontalStressScriptRendererTest` 覆盖兼容及新增模型。
- [x] 在 `CurveCalcTaskExecutor` 按共同井段逐点校验压力 MD，静态曲线按同 MD 匹配。由 `HorizontalStressPorePressureVersions` 按确切版本读取正式 PP，保持空样点。覆盖规则网格和单点共同井段。
- [x] 通过 `HorizontalStressResults` 回读同一已发布版本的两条曲线、原 MD/TVD 和实际配置。已有计算通知字段保持兼容。
- [ ] 在专用曲线执行协议和普通成果存储支持显式原 MD 后，验证非等距共同井段正式发布。

## 2. 前端模型与版本选择

- [x] 修改 `horizontal-stress.vue`、`store.ts`、`horizontal-stress-calculation-body.ts`。支持三模型、每模型两向参数回显、校验和当前井提交。
- [x] 修改 `service/in-situ-stress.ts` 对接拟定的当前井正式 PP 版本查询。通过同井已勾选曲线、物理角色、单位和版本识别候选，用 PP 来源 OB 设置默认值并展示手动替换差异。
- [x] 按版本回读成对成果后更新模板，并提供成果 TVD 剖面。切井或编辑输入后，迟到成果保留其发布归属，活动表单继续显示本次输入。

## 3. 验证

- [x] 使用目标测试选择器运行 Smart-Geo 控制器、公式、输入准备、任务收尾、回读和迁移回归。七个测试类共 222 项通过，任务收尾最后一处修订后独立重跑 131 项通过。
- [x] 用 node:test 验证前端请求、候选与模板，在 Chrome DevTools 核对三个模型字段，并构建 tet-smart-log。
- [ ] 跑通 REQ-044 的正式孔压版本查询和生产版 `HorizontalStressPorePressureVersions`，用真实压力参考面元数据验收 OB 改选和 REQ-043／044／045 串联。固定算例与本地表单验证可独立执行。
- [x] 检查两个仓库的工作区差异。前端地应力及模板解析 76 项通过，水平主应力模板集成 2 项通过，生产构建成功。扩展模板回归中的岩石弹性用例在提交基线可复现同样失败，应用全量类型检查有存量配置及类型错误。
- [ ] 使用同井授权业务数据验证正式双成果和历史回读、手动改选 OB 的可信参考面，以及三组预览图道与正式成果一致性。

## 4. 早期预览方案及验证记录

- [x] 增加只读 `POST /horizontal-stress/preview`，和任务执行共用同井及压力参考面检查、原 MD 对齐、轨迹映射。模型公式、无效点及结果顺序覆盖固定样本。
- [x] 新页签操作分为「预览计算」和「保存成果」。正式保存走原 `/trigger`，传预览指纹。后端在创建任务前及取得正式样本后各校验一次。旧接口调用可省略指纹。
- [x] 同步显示压力输入、弹性输入、水平主应力成果三组曲线。预览最多 12,000 个显示采样点，完整井段用于核对指纹和判断能否保存。降采样用实际 TVD 记录缺测断点，露出孤立有效样点。
- [x] 覆盖修改参数或切井后过期预览、取消、全空、同名覆盖续提、重复提交和迟到回读。使用 Chrome DevTools 核对真实页签按钮并用固定样本渲染三组图道。
- [x] 六组后端回归 233 项、前端地应力和模板解析回归 85 项均通过，tet-smart-log 生产构建通过。
