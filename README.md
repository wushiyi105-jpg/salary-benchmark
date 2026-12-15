# 薪酬对标

薪酬数据库工具：把「这个岗位给多少钱合理」拆成可复算的城市折算、加权分位与定位判断。本仓从
「HR/招聘」场景的独立任务出发，不做招聘渠道，也不做候选人推荐，更不是通用聊天壳。

## 当前阶段

阶段 C：运行时模型真实参与核心任务。城市系数、样本折算、三口径加权分位、当前定位与涨幅差全部由
程序确定性计算；模型先通过 7 个只读工具取证，再逐样本解释可比性、说明排除原因、组织定位叙述并
给出待确认动作。每个工具观察落 SHA，计划与轨迹入库，输出必须通过 20 项门禁才能落库为正式对象。

0.4.2 补充了真实模型暴露的协议加固：工具描述携带 `args_schema`、终稿必须覆盖推荐口径全部样本、
门禁失败可带反馈重交、Agent JSON 支持围栏/尾随说明、CLI 延迟创建 Store 并固定 LF 导出。
2026-12-15 在最终提交上以真实 `deepseek-flash` 复跑 T1/T2，均 20/20 门禁通过；T3 缺字段输入
exit 2 且无 DB/成稿。具体 review ID、SHA 与原始交换见独立交付案卷，仓库不记录易变 ID。
真实用户采用材料尚未取得，L3 仍为待验证。

## 领取与执行

- CLI：`python -m salary_benchmark agent -i examples/salary-benchmark-case.json -s out/statement.md`
- Web：工作台一键运行或 `POST /agent/reports`
- 流程：`salary_overview` → 按需 `target_detail` / `caliber_detail` / `sample_detail` /
  `stance_detail` / `problem_detail` / `source_lookup` → final；步数上限 5，终稿前至少两个不同工具成功。
- BYOK：`python -m salary_benchmark settings-set --base-url … --model … --api-key …`，或 Web `/settings`；
  每次调用逐字段解析，外部非空 `LLM_*` 优先，SQLite 保存值回退；空 Key 不发 `Authorization`。
- 可信确认：确认/编辑前从原始 case 重建完整 facts、门禁和 Markdown，绑定原模型稿、模型输出、
  编辑前态与逐字段日志；Agent 计划按记录轨迹逐步重放，篡改返回 409。

## 核心模型任务

> 结合岗位职责与核算分位解释可比性并选择对标样本

正式产物：薪酬分位对照说明

## 硬事实怎么算

| 步骤 | 规则 |
| --- | --- |
| 样本可用性 | 岗位族一致、职级差 ≤ 1、城市有系数、更新 ≤ 365 天、年包 5-300 万元；不满足即按 FAMILY/LEVEL/CITY/STALE/RANGE 剔除并写明原因 |
| 城市折算 | 折算年包 = 样本年包 × 目标城市系数 ÷ 样本城市系数，保留一位小数 |
| 时效加权 | 90 天内 1.0、180 天内 0.8、365 天内 0.6 |
| 三口径 | A 同城同级、B 同级跨城折算、C 邻级跨城折算，各自算加权 P25/P50/P75 与样本量 |
| 口径选择 | 按 A→B→C 取第一个样本量 ≥ 5 的口径；都不足则取样本最多的口径并提示「口径样本不足」 |
| 定位与涨幅 | 当前年包相对 P25/P50/P75 定位，距各分位百分比保留一位小数 |
| 年包口径 | 申报年包与「月薪 ×（12+年终月数）」相差超过 0.5 万元即提示「年包口径不一致」 |

## 20 项门禁

- G1 结构（6 项）：summary 长度、sample_rows / excluded / positioning / checks / risks 结构与长度。
- G2 覆盖（4 项）：阻断问题全覆盖、推荐口径样本全覆盖、排除样本全覆盖、不得混用其他口径分位。
- G3 数字（4 项）：P25/P50/P75、口径与样本数、当前年包与定位、距 P50 百分比必须逐字照抄。
- G4 证据（2 项）：样本编号须属于推荐口径、职责引文须为原文连续片段。
- G5 可执行（1 项）：待确认事项必须含确认动作。
- G6 锚定（2 项）：可比性说明须有事实锚点、定位叙述须带数字。
- G7 用语（1 项）：不得出现保证涨薪、包涨等越界承诺。

## 快速开始

```bash
python -m venv .venv
. .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

# 1) 只校验输入，写出 model_pending 草稿
python -m salary_benchmark intake -i examples/salary-benchmark-case.json -o draft.json

# 2) 调用运行时模型（需配置 LLM_BASE_URL / LLM_MODEL / LLM_API_KEY），经门禁后落库
python -m salary_benchmark run -i examples/salary-benchmark-case.json -s out/statement.md

# 3) 查看 / 导出 / 修订 / 确认 / 历史
python -m salary_benchmark show SB-XXXXXXXXXXXX
python -m salary_benchmark export SB-XXXXXXXXXXXX -o out/statement.md
python -m salary_benchmark revise SB-XXXXXXXXXXXX -p patch.json
python -m salary_benchmark confirm SB-XXXXXXXXXXXX
python -m salary_benchmark history
python -m salary_benchmark doctor

# 4) agent 领取与 BYOK
python -m salary_benchmark agent -i examples/salary-benchmark-case.json -s out/statement.md
python -m salary_benchmark settings-set --base-url https://api.example.com/v1 --model model-name --api-key sk-xxx
python -m salary_benchmark settings-show|settings-probe|settings-clear
```

Web：`uvicorn salary_benchmark.iface.web:app --reload`。页面 `GET /`、`/workbench`、`/method`、
`/assistant`、`/settings`、`/about`、`/reports/{id}/page`；接口 `POST /intake`、`POST /reports`、
`POST /agent/reports`、`GET /api/settings`、`POST /api/settings`、`DELETE /api/settings`、
`POST /api/settings/probe`、`GET /reports`、`GET /reports/{id}`、`GET /reports/{id}/sheet`、
`POST /reports/{id}/edits`、`POST /reports/{id}/confirm`、`POST /reports/{id}/confirm-page`、
`GET /sample`、`GET /healthz`。

## 样例结果（合成数据）

`examples/salary-benchmark-case.json` 共 12 条样本：可用 9 条、剔除 3 条（岗位族不符、样本过期、
年包异常）。口径 A 4 条不足，B 7 条充足，C 9 条；采用 B 后 P25 26.0 / P50 28.0 / P75 28.8 万元，
当前年包 25.0 万元定位「低于 P25」，距 P50 12.0%、距 P75 15.2%，4 条提醒（口径样本不足、
年包口径不一致、低于 P25、样本待更新），0 阻断。

## 目录

```text
salary_benchmark/
  domain/       spec 常量、facts 硬算、model 传输、gate 门禁、tools 只读取证、plan 计划校验、
                ai_settings BYOK、render 成稿、store 存储、engine 编排
  iface/        Typer CLI / FastAPI Web
  templates/    落地、工作台、方法、助手、设置、可靠性、详情
  static/       样式与工作台/设置脚本
examples/       合成输入
docs/           商用标准、AI 能力边界、页面清单、85 分自检、构建状态、截图
tests/          契约、事实、模型、门禁、端到端、agent 循环、加固与实际产物证据
```

## 开发边界

- Python 3.10+；依赖见 `pyproject.toml`。
- 不在仓库内提交真实 Key；`.env.example` 仅列变量名。
- 测试与 CI 只用合成 OpenAI 兼容 HTTP 端点，不使用真实薪酬库；真实数据效果另行记录。
- 商用标准全文见 `docs/PRODUCT_STANDARD.md`，能力边界见 `docs/AI_CAPABILITIES.md`。

## 作者

Arabella Windsor · GitHub @wushiyi105-jpg · BeatrizHeinbach@outlook.com
