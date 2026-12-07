# 泥质含量公式扩展实施计划

> 采用 subagent-driven-development 分工执行，沿用 Java 工作区的只读 Git 规则。

**目标** 支持 CGR/KTH、SP、RT，手动计算和一键快速解释共享公式。

**架构** VSH 配置按 `method` 选择输入曲线和参数。前端负责编辑、回显与触发。后端按段验证和渲染，复用现有任务链路。

**技术栈** Vue 3、TypeScript、Pinia、Java 25、Spring Boot、Maven。

设计依据为 [泥质含量公式扩展设计](../specs/2026-12-07-vsh-formulas-design.md)。工作基线为 `smart-geo c665010` 和 `tet-smart-log 7532447`，两子仓开始时均无源码差异。

## Chunk 1: 配置与计算

### Task 1: smart-geo

文件范围为 `smart-geo-server/src/main/java/com/tet/smartgeo/common/consts/CalcMethod.java`、`service/curve/calc/vsh/{VshCalcConfig,VshCalcConverter}.java`、`service/curve/calc/script/` 内 VSH 渲染器、`service/curvecalc/TaskCenterCurveCalcServiceImpl.java`、`service/quickinterpret/QuickInterpretPlanner.java` 与对应测试。核对 `VshCurveCalcController` 的 OpenAPI 说明，必要时仅更新 VSH 文案。

- [x] 先扩展 VSH 转换和快速解释计划测试。构造同时包含旧 GR 及三种方法的配置，验证两个曲线来源、参数回显、无效配置拒绝和 VSH 被快速解释启用。记录改动前的失败。
- [x] 在既有 `formations` 中使用方法区分字段。保留 `NATURAL_GAMMA/gammaCurve/gcur/grMa/grSh`。新增 `VSH_CGR/cgrCurve/gcur/cgrMa/cgrSh`、`VSH_SP/spCurve/spMin/spMax` 和 `VSH_RT/rtCurve/rLim/rSh/b`。曲线引用继续用 `{name, caseDatasetId}` 或 `{name, dpDatasetId}`。
- [x] 在 VSH 保存与触发的转换路径复用新方法的参数校验。从现有脚本渲染器接入公式，CGR/KTH 与 GR 复用归一化表达式。按设计先判断缺测，再做截断和幂运算。手动任务四种方法共享 `[0,1]` 值域，一键快速解释的 VSH 允许列表同步扩展。
- [x] 验证 VSH DTO 序列化兼容、边界表达式、混合方法的输出值域、快速解释下游绑定。使用 `mvn -pl smart-geo/smart-geo-server -am "-Dtest=VshCalcConverterTest,VshCurveCalcControllerTest,NaturalGammaScriptRendererTest,VshFormulaScriptRendererTest,QuickInterpretPlannerTest,QuickInterpretEngineTest,TaskCenterCurveCalcServiceImplTest" "-Dsurefire.failIfNoSpecifiedTests=false" test` 从 `srv-workspace` 运行相关用例，命令中的新增测试类名随实现收敛。

### Task 2: tet-smart-log

文件范围为 `src/service/types/reservoir-parameter-interpretation.ts` 和 `src/views/reservoir-parameter-interpretation/` 内 VSH 的类型、面板、配置转换、草稿及频数图和相关测试。快速解释入口由后端返回步骤状态，现有前端入口消费相同结构。

- [x] 先在 `utils/shale-config.test.mjs` 增加四种方法的序列化与回显测试，覆盖 SP 的零端点。补配置不完整的回归，记录改动前失败。
- [x] 扩展方法选项和编辑字段，按方法提交对应参数。沿用现有输入曲线组件，显示新方法单位，列表和频数图使用当前方法端点。切换方法时更新当前方法的字段，避免发送上一方法的私有参数。
- [x] 使计算入口只依赖后端配置请求，不生成新方法的前端计算脚本。保持弹窗保存草稿、计算时保存配置再触发、同名输出确认继续触发的顺序。
- [x] 从 `aggregation-platform-4/children/tet-smart-log` 运行 `node --test src/views/reservoir-parameter-interpretation/utils/shale-config.test.mjs src/views/reservoir-parameter-interpretation/utils/shale-save-flow.test.mjs src/views/reservoir-parameter-interpretation/utils/shale-histogram.test.mjs src/views/reservoir-parameter-interpretation/utils/shale-calculation.test.mjs src/views/reservoir-parameter-interpretation/utils/calculation-request-lifecycle.test.mjs`。运行 `npm run build`，检查指定本地页面能打开泥质含量入口和新方法弹窗。

### Task 3: 集成验收

- [x] 对比两个子仓实际差异和设计，使用 `git diff --check` 检查格式。核对请求字段及方法名完全一致。
- [ ] 在可运行联调服务时，用混合配置验证保存、刷新回显、手动计算和快速解释。用两种入口的同一输入网格比对 VSH，验证 SP 缺测及 RT 缺测与有效 0 的区别。RT 取 `rLim=20, rSh=2, b=2, Rt=10` 时，输出为 `1/3`。若当前环境缺少可用服务或数据，保留实际完成的测试证据和具体缺口。
