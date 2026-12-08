# 饱和度公式扩展实施计划

用 subagent-driven-development 执行，按 test-driven-development 验证。后端遵循 Java 协作的只读 Git 规则。

**目标** 手动计算和快速解释支持印度尼西亚、Simandoux、改进 Simandoux。

**架构** 沿用 Vue 3 表单、Spring Boot 饱和度接口、AviatorScript 脚本与现有数据链路。两路共用公式编辑和后端执行定义。[已确认设计](../specs/2026-12-07-saturation-formulas-design.md)

**基线** 前端 `ec004b5`，后端 `86f8d99`，均处于 `AI-development`。前端已有地应力三文件改动，保留。

**契约** `ARCHIE` 维持原样。三种新方法共用 `porCurve`、`rdCurve`、`vshCurve`、`a`、`m`、`n`、`Rw`、`Rsh`。普通 `SW_SIMANDOUX` 另有 `d`，默认 1，改进式 `SW_SIMANDOUX_MOD` 固定 1。API 字段 `Rw` 与 `Rsh` 大写开头。

## Chunk 1 前后端实现

- [x] 后端先扩展 `smart-geo-server/src/test/java/com/tet/smartgeo/service/curve/calc/sgas/SGasCalcConverterTest.java` 和 `controller/curvecalc/SGasCurveCalcControllerTest.java`，覆盖四法混合配置、字段往返和错误契约。红测后在对应 main 包扩展 `SGasCalcConfig`、`SGasCalcConverter`、`SGasInputRole`、`CalcMethod` 和控制器 OpenAPI。
- [x] 后端在对应 `service/curve/calc/script` 包添加新公式渲染与定向测试。Q1 参考输入产生 0.036283 与 0.034057，印度尼西亚产生 0.754543。不同 m/n 按协议数值求根，验证两方法残差、无根与 C=0.05 边界。实际脚本通过 41 个独立 Aviator 用例。手动计算 `TaskCenterCurveCalcServiceImpl` 共用现有 [0,1] 输出任务约束，新增公式脚本自身进行置空处理。
- [x] 后端扩展 `service/quickinterpret/QuickInterpretPlanner`、`QuickInterpretEngine` 与对应测试。前置成果按角色绑定 POR/VSH，RD 为配置源，页面配置模式三条均读取配置，兼容旧 Archie，沿用现有采样及无效值路径。覆盖同名同源、前置缺失和独立层段，保护旧渗透率绑定。
- [x] 前端先扩展 `src/views/reservoir-parameter-interpretation/utils/saturation-config.test.mjs` 复现新配置保存、回显和验证失败。更新同目录 `saturation-config.ts`、同页面 `components/saturation-panel.vue`、`store.ts`、`types.ts`、`src/service/types/reservoir-parameter-interpretation.ts`、`src/i18n/saturation.ts`。保留原页面行为、旧 Archie 输出与点击计算保存时机，新公式的曲线和参数按方法呈现。

## Chunk 2 复核与验收

- [x] 前端运行 `node --test`，覆盖页面 `utils/saturation-*.test.mjs`、`calculation-request-lifecycle.test.mjs` 和 `quick-interpretation-lifecycle.test.mjs`，59 项通过，`npm run build` 通过。核对 Rsh 只从同层位已保存的电阻率法泥质配置回填，已有值优先，缺少匹配时留空。
- [x] 后端从 `srv-workspace` 定向运行 `mvn -o -pl smart-geo/smart-geo-server -am "-Dtest=SGas*Test,*Saturation*Test,ArchieScriptRendererTest,TaskCenterCurveCalcServiceImplTest,QuickInterpretPlannerTest,QuickInterpretEngineTest" "-Dsurefire.failIfNoSpecifiedTests=false" test`，175 项通过。相同代码的独立 reactor 副本也通过。
- [x] 阅读前后端 diff，复核保存时机与输出合同，运行 `git diff --check`。快速解释的混合层位缺少已规划的 VSH 时按现有规则禁用整步。使用 Chrome DevTools 核对弹窗标签、方法切换和小数输入。
- [ ] 在部署本次后端版本的联调环境检查手动与快速解释的真实结果写回，特别检查手动任务缺测标记的端到端保留。
