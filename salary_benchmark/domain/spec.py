"""Fixed vocabulary, thresholds and gate metadata for salary_benchmark."""
from __future__ import annotations

ARTIFACT_KIND = "薪酬分位对照说明"
MODEL_TASK = "结合岗位职责与核算分位解释可比性并选择对标样本"
DIFFERENCE = "薪酬数据库工具：算分位、看定位，不做招聘渠道，也不做候选人推荐"

# 职级由低到高；邻级口径允许 ±1 级，跨级样本一律不进对标池。
LEVELS = ("P4", "P5", "P6", "P7")

# 口径样本量下限；低于该值时该口径只作参考，不能作为主口径。
MIN_SAMPLES = 5
# 样本有效期与权重分档：超过有效期直接剔除，超 180 天降权并提示待更新。
MAX_SAMPLE_AGE_DAYS = 365
STALE_SAMPLE_DAYS = 180
RECENCY_FULL_DAYS = 90
RECENCY_MID_WEIGHT = 0.8
RECENCY_OLD_WEIGHT = 0.6
# 年包合理区间（万元）与申报口径容差。
PACKAGE_FLOOR = 5.0
PACKAGE_CEILING = 300.0
PACKAGE_TOLERANCE = 0.5
BONUS_MONTHS_MAX = 24.0

CALIBERS = (
    {"code": "A", "label": "A-同城同级", "scope": "同城、同职级，不折算"},
    {"code": "B", "label": "B-同级跨城折算", "scope": "同职级、跨城按城市系数折算"},
    {"code": "C", "label": "C-邻级跨城折算", "scope": "职级上下浮动一级、跨城按系数折算"},
)

POSITIONS = ("低于 P25", "P25-P50", "P50-P75", "高于 P75")

# 问题码：程序先判定，模型必须逐条响应。
PROBLEMS: dict[str, dict[str, str]] = {
    "B-CITY": {
        "severity": "阻断",
        "basis": "目标城市不在城市系数表内，无法做跨城折算",
        "require": "说明城市系数缺失，给出补录或改用同城口径的处置",
        "token": "城市系数缺失",
    },
    "B-NO-SAMPLE": {
        "severity": "阻断",
        "basis": "三个口径都没有可用样本，分位无法核算",
        "require": "说明无可比样本，不得编造分位",
        "token": "无可比样本",
    },
    "R-SMALL": {
        "severity": "提醒",
        "basis": "首选口径样本量低于 5 条，已改用其他口径",
        "require": "提示该口径样本不足",
        "token": "口径样本不足",
    },
    "R-PACKAGE": {
        "severity": "提醒",
        "basis": "申报年包与月薪×（12+年终月数）折算值相差超过 0.5 万元",
        "require": "提示年包口径不一致，要求确认口径",
        "token": "年包口径不一致",
    },
    "R-BELOW": {
        "severity": "提醒",
        "basis": "当前年包低于推荐口径 P25",
        "require": "提示低于 P25 与保留风险",
        "token": "低于 P25",
    },
    "R-ABOVE": {
        "severity": "提醒",
        "basis": "当前年包高于推荐口径 P75",
        "require": "提示高于 P75，涨幅空间有限",
        "token": "高于 P75",
    },
    "R-STALE": {
        "severity": "提醒",
        "basis": "推荐口径内存在超过 180 天的样本",
        "require": "提示样本待更新",
        "token": "样本待更新",
    },
}

LIMITS = {
    "summary_min": 150,
    "summary_max": 450,
    "rows_min": 2,
    "rows_max": 10,
    "comparability_min": 20,
    "comparability_max": 120,
    "quote_min": 10,
    "quote_max": 120,
    "excluded_max": 10,
    "excluded_reason_min": 20,
    "excluded_reason_max": 100,
    "positioning_min": 3,
    "positioning_max": 4,
    "positioning_text_min": 30,
    "positioning_text_max": 160,
    "check_min": 2,
    "check_max": 4,
    "check_text_min": 15,
    "check_text_max": 80,
    "risk_min": 2,
    "risk_max": 3,
    "risk_text_min": 20,
    "risk_text_max": 100,
}

CONFIRM_WORDS = ("确认", "核实", "核对", "复核", "问清", "书面", "对账", "访谈")

FORBIDDEN_PHRASES = (
    "保证涨薪",
    "一定涨到",
    "包涨",
    "百分百匹配",
    "承诺涨薪",
    "直接调薪",
    "必须加薪",
    "不看分位",
)

OUTPUT_KEYS = ("summary", "sample_rows", "excluded", "positioning", "checks", "risks")
SAMPLE_KEYS = ("sample_id", "comparability", "quote")
EXCLUDED_KEYS = ("sample_id", "reason")

GATE_CHECKS = 20
SCHEMA_VERSION = "0.2"
