# 页面清单

| # | 路径 | 页面 | 内容 | 截图 |
| --- | --- | --- | --- | --- |
| 1 | `/` | 落地 | 定位、20 项门禁说明、已有对照卡列表 | `01-landing.png` |
| 2 | `/workbench` | 工作台 | 案例 JSON、载入样例、运行模型、样本/口径/定位结果 | `02-workbench.png` |
| 3 | `/reports/{id}/page` | 对照详情 | 摘要、样本可比性与职责原文、排除原因、分位定位、风险、问题码、四层摘要、确认 | `03-detail.png` |
| 4 | `/method` | 方法 | 城市折算、时效加权、三口径分位、口径选择、阻断/提醒 | `04-method.png` |
| 5 | `/assistant` | 模型助手 | 7 个只读工具说明与 tool-or-final 协议 | `05-assistant.png` |
| 6 | `/settings` | 设置 | BYOK 地址/模型/Key、掩码状态、试连通、清除 | `06-settings.png` |
| 7 | `/about` | 可靠性 | 门禁、摘要、确认重放与边界 | `07-about.png` |

响应式：`08-landing-390.png`、`09-method-390.png` 为 390 宽移动视口，无横向滚动。

截图来源：`.tmp/sb_synth.py` 用合成 HTTP 生成 `SB-5346B34BAF58` 写入 `.tmp/sb-shot.sqlite3`，
uvicorn 35751/35752 + Edge 截图。所有岗位、城市与薪酬样本均为合成占位，不含真实薪酬数据。
