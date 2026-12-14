# Changelog

## 0.4.1 - 2026-12-15

- SB-R1：确认/编辑前从原始 case 重建完整 facts 与门禁；绑定原模型稿、模型输出、
  当前输出、编辑日志与模型元数据；保存 Markdown 字节和 SHA，Agent 计划严格重放。
- SB-R2：配置改为逐字段实时生效；外部非空 `LLM_*` 优先，SQLite 回退；空 Key 不发
  `Authorization`，`clear` 不删除显式外部 Key。
- SB-R3：新增实际产物证据（双合法 base、失败后继续的 Agent 轨迹、合法编辑确认、
  live BYOK、manifest 与一字节篡改），CI 生成并上传 test-evidence。

## 0.4.0 - 2026-12-12

- 阶段 C：新增 7 个只读工具（salary_overview / target_detail / caliber_detail /
  sample_detail / stance_detail / problem_detail / source_lookup），模型先取证再出六键结论。
- agent 循环：tool-or-final、步数上限 5、观察 SHA、计划 SHA、至少两个不同工具才可终稿；
  未知工具 409，无模型 503，非法输出 502。
- 多页 UI：落地、工作台、方法、模型助手、设置、可靠性、详情七页 + static 资源 + 390 宽响应式。
- BYOK：SQLite 单行 + nonce 封印 + 末四位；CLI settings-show/set/clear/probe，Web /api/settings。
- 确认重放：逐工具重放观察与 SHA，输入/事实摘要不一致返回 409。
- 文档与证据：PAGES、SELF_CHECK（98/100）、9 张截图、合成与 agent 两份 HTTP 证据。

## 0.2.0 - 2026-12-11

- 领域层：城市系数折算、时效加权、三口径加权分位（P25/P50/P75）、推荐口径选择、
  当前定位与涨幅差、申报年包与月薪折算差额，全部由程序确定性计算。
- 模型层：单次 HTTP 调用输出六键对照说明（summary / sample_rows / excluded /
  positioning / checks / risks），职责引文必须为样本职责原文连续片段。
- 门禁：七族 20 项，覆盖结构、阻断与样本覆盖、数字照抄、引文归属、确认动作、
  事实锚点、禁用话术。
- 接口：CLI 8 命令（intake/run/show/export/revise/confirm/history/doctor）、
  Web 11 端点、工作台与详情页、SQLite 多版本与确认前摘要复核。
- 测试与 CI：契约、事实、模型、门禁变异与端到端；双版本矩阵与合成 HTTP 证据断言。

## 0.1.0 - 2026-12-10

- 阶段 A 原创骨架、输入样例、契约测试与基础 CI。
