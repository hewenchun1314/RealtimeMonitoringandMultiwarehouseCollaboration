# 渗透率公式扩展实施计划

用 subagent-driven-development 分工，后端遵循 Java 工作区只读 Git 规则。依据 [已确认设计稿](../specs/2026-12-07-perm-formulas-design.md)。

**目标** 新增声—感组合、孔隙度—粒度中值法，手动计算和快速解释复用公式。

**架构** 沿用 Vue 3 表单和 Spring Boot 渗透率接口，按 `method` 区分层位参数。计算和采样使用现有路径。

## Chunk 1 实现和验证

- [x] 后端先在 `PermCalcConverterTest` 增加两方法混合配置的往返用例。扩展 `PermCalcConfig`、`PermInputRole`、`PermCalcConverter` 和 `CalcMethod`，新增 `PERM_AC_RT/dtcCurve/rtCurve`、`PERM_MD/porCurve/md/d1`，保留 `TIMUR` 和 `SELF_MODEL`。
- [x] 后端在现有 script 包添加两种公式渲染，覆盖数值、缺测和无效输入。沿用手动任务网格，四法使用兼容的 PERM 输出约束。快速解释中的 DTC 和 RT 使用配置曲线，粒度中值法在使用前置成果模式时使用本次 POR。覆盖最近邻、同名曲线与缺测边界。实际生成的公式脚本通过 23 个离线数值用例。
- [x] 前端先扩展 `utils/permeability-config.test.mjs`，覆盖新配置提交、回显和无效输入。扩展编辑弹窗、配置转换、类型和计算状态，复用现有曲线选择器。保留点击「计算」先保存再触发及冲突重试流程。
- [x] 后端从 `srv-workspace` 运行 `mvn -o -pl smart-geo/smart-geo-server -am "-Dtest=Perm*Test,TimurScriptRendererTest,SelfModelPermScriptRendererTest,QuickInterpretPlannerTest,QuickInterpretEngineTest,TaskCenterCurveCalcServiceImplTest" "-Dsurefire.failIfNoSpecifiedTests=false" test`，187 项通过。
- [x] 前端从 `tet-smart-log` 用 `node --test` 运行 `src/views/reservoir-parameter-interpretation/utils` 下的 `permeability-*.test.mjs`、`calculation-request-lifecycle.test.mjs` 和 `quick-interpretation-lifecycle.test.mjs`，59 项通过。生产构建通过。
- [x] 使用 Chrome DevTools 检查新方法、Timur 默认项、弹窗宽度及标签，复测 Md 默认值与 D1 小数输入。
- [ ] 在使用本次后端版本的联调环境，检查真实手动任务的异步采样及两入口的成果写回。
