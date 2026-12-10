"""Deterministic city normalisation, weighted percentiles and problem detection."""
from __future__ import annotations

from datetime import date
from typing import Any

from salary_benchmark.domain.spec import (
    BONUS_MONTHS_MAX,
    CALIBERS,
    LEVELS,
    MAX_SAMPLE_AGE_DAYS,
    MIN_SAMPLES,
    PACKAGE_CEILING,
    PACKAGE_FLOOR,
    PACKAGE_TOLERANCE,
    RECENCY_FULL_DAYS,
    RECENCY_MID_WEIGHT,
    RECENCY_OLD_WEIGHT,
    STALE_SAMPLE_DAYS,
)

EXCLUDE_LABELS = {
    "FAMILY": "岗位族不符",
    "LEVEL": "职级跨度超出",
    "CITY": "城市系数缺失",
    "STALE": "样本过期",
    "RANGE": "年包异常",
}


class FactsError(ValueError):
    """Raised when the program cannot derive deterministic benchmark facts."""


def _require(mapping: Any, field: str, label: str) -> Any:
    if not isinstance(mapping, dict) or field not in mapping:
        raise FactsError(f"{label} must contain {field}")
    return mapping[field]


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FactsError(f"{label} must be a non-empty string")
    return value.strip()


def _number(value: Any, label: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FactsError(f"{label} must be a number")
    number = float(value)
    if not low <= number <= high:
        raise FactsError(f"{label} must be between {low} and {high}")
    return round(number, 3)


def _str_list(value: Any, label: str, allow_empty: bool = False) -> list[str]:
    if not isinstance(value, list) or (not value and not allow_empty):
        raise FactsError(f"{label} must be a non-empty array")
    items = [_text(item, f"{label}[]") for item in value]
    if len(set(items)) != len(items):
        raise FactsError(f"{label} must not contain duplicates")
    return items


def _date(value: Any, label: str) -> date:
    text = _text(value, label)
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise FactsError(f"{label} must be an ISO date") from exc


def _level(value: Any, label: str) -> str:
    text = _text(value, label)
    if text not in LEVELS:
        raise FactsError(f"{label} must be one of {list(LEVELS)}")
    return text


def _cities(raw: Any) -> dict[str, float]:
    if not isinstance(raw, list) or not raw:
        raise FactsError("facts.cities must be a non-empty array")
    table: dict[str, float] = {}
    for index, item in enumerate(raw):
        label = f"cities[{index}]"
        if not isinstance(item, dict):
            raise FactsError(f"{label} must be an object")
        city = _text(_require(item, "city", label), f"{label}.city")
        if city in table:
            raise FactsError("facts.cities must not repeat a city")
        table[city] = _number(
            _require(item, "coefficient", label), f"{label}.coefficient", 0.5, 2.5
        )
    return table


def _target(raw: Any) -> dict[str, Any]:
    label = "facts.target"
    if not isinstance(raw, dict):
        raise FactsError(f"{label} must be an object")
    bonus = _number(
        _require(raw, "bonus_months", label), f"{label}.bonus_months", 0.0, BONUS_MONTHS_MAX
    )
    monthly = _number(
        _require(raw, "monthly_base", label), f"{label}.monthly_base", 0.5, 100.0
    )
    current = _number(
        _require(raw, "current_annual", label), f"{label}.current_annual", 1.0, 500.0
    )
    computed = round(monthly * (12 + bonus), 1)
    return {
        "position_id": _text(_require(raw, "position_id", label), f"{label}.position_id"),
        "title": _text(_require(raw, "title", label), f"{label}.title"),
        "job_family": _text(_require(raw, "job_family", label), f"{label}.job_family"),
        "level": _level(_require(raw, "level", label), f"{label}.level"),
        "city": _text(_require(raw, "city", label), f"{label}.city"),
        "current_annual": current,
        "monthly_base": monthly,
        "bonus_months": bonus,
        "computed_annual": computed,
        "package_gap": round(abs(current - computed), 1),
        "responsibilities": _str_list(
            _require(raw, "responsibilities", label), f"{label}.responsibilities"
        ),
        "duty_keywords": _str_list(
            _require(raw, "duty_keywords", label), f"{label}.duty_keywords"
        ),
    }


def _weight(age_days: int) -> float:
    if age_days <= RECENCY_FULL_DAYS:
        return 1.0
    if age_days <= STALE_SAMPLE_DAYS:
        return RECENCY_MID_WEIGHT
    return RECENCY_OLD_WEIGHT


def _sample(raw: Any, index: int, as_of: date, table: dict[str, float]) -> dict[str, Any]:
    label = f"samples[{index}]"
    if not isinstance(raw, dict):
        raise FactsError(f"{label} must be an object")
    updated = _date(_require(raw, "updated_at", label), f"{label}.updated_at")
    age_days = (as_of - updated).days
    if age_days < 0:
        raise FactsError(f"{label}.updated_at must not be later than facts.as_of")
    city = _text(_require(raw, "city", label), f"{label}.city")
    return {
        "sample_id": _text(_require(raw, "sample_id", label), f"{label}.sample_id"),
        "source": _text(_require(raw, "source", label), f"{label}.source"),
        "city": city,
        "coefficient": table.get(city),
        "job_family": _text(_require(raw, "job_family", label), f"{label}.job_family"),
        "level": _level(_require(raw, "level", label), f"{label}.level"),
        "annual_package": _number(
            _require(raw, "annual_package", label), f"{label}.annual_package", 0.1, 1000.0
        ),
        "responsibilities": _text(
            _require(raw, "responsibilities", label), f"{label}.responsibilities"
        ),
        "updated_at": updated.isoformat(),
        "age_days": age_days,
        "weight": _weight(age_days),
    }


def _exclusion(
    sample: dict[str, Any], target: dict[str, Any], table: dict[str, float]
) -> tuple[str, str] | None:
    if sample["job_family"] != target["job_family"]:
        return (
            "FAMILY",
            f"岗位族为 {sample['job_family']}，与目标 {target['job_family']} 不同，职责不可比",
        )
    if abs(LEVELS.index(sample["level"]) - LEVELS.index(target["level"])) > 1:
        return (
            "LEVEL",
            f"职级 {sample['level']} 与目标 {target['level']} 相差超过一级，跨度不可比",
        )
    if sample["city"] not in table:
        return ("CITY", f"城市 {sample['city']} 缺城市系数，无法折算到目标城市")
    if sample["age_days"] > MAX_SAMPLE_AGE_DAYS:
        return (
            "STALE",
            f"样本更新于 {sample['updated_at']}，距今 {sample['age_days']} 天超过 365 天",
        )
    if not PACKAGE_FLOOR <= sample["annual_package"] <= PACKAGE_CEILING:
        return (
            "RANGE",
            f"年包 {sample['annual_package']} 万元超出 5-300 万元合理区间，疑似口径错误",
        )
    return None


def _weighted_quantile(pairs: list[tuple[float, float]], ratio: float) -> float:
    total = sum(weight for _, weight in pairs)
    if total <= 0:
        raise FactsError("sample weights must be positive")
    target = ratio * total
    cumulative = 0.0
    for value, weight in pairs:
        cumulative += weight
        if cumulative >= target - 1e-9:
            return round(value, 1)
    return round(pairs[-1][0], 1)


def _in_caliber(code: str, sample: dict[str, Any], target: dict[str, Any]) -> bool:
    if code == "A":
        return sample["city"] == target["city"] and sample["level"] == target["level"]
    if code == "B":
        return sample["level"] == target["level"]
    distance = abs(LEVELS.index(sample["level"]) - LEVELS.index(target["level"]))
    return distance <= 1


def _caliber(spec: dict[str, str], eligible: list[dict[str, Any]], target: dict[str, Any]) -> dict:
    members = [sample for sample in eligible if _in_caliber(spec["code"], sample, target)]
    pairs = sorted((sample["normalized"], sample["weight"]) for sample in members)
    count = len(members)
    return {
        "code": spec["code"],
        "label": spec["label"],
        "scope": spec["scope"],
        "sample_ids": [sample["sample_id"] for sample in members],
        "n": count,
        "p25": _weighted_quantile(pairs, 0.25) if count else None,
        "p50": _weighted_quantile(pairs, 0.50) if count else None,
        "p75": _weighted_quantile(pairs, 0.75) if count else None,
        "sufficient": count >= MIN_SAMPLES,
    }


def _position(current: float, p25: float, p50: float, p75: float) -> str:
    if current < p25:
        return "低于 P25"
    if current < p50:
        return "P25-P50"
    if current < p75:
        return "P50-P75"
    return "高于 P75"


def _stance(target: dict[str, Any], caliber: dict[str, Any]) -> dict[str, Any]:
    current = target["current_annual"]
    return {
        "label": _position(current, caliber["p25"], caliber["p50"], caliber["p75"]),
        "caliber": caliber["label"],
        "p25": caliber["p25"],
        "p50": caliber["p50"],
        "p75": caliber["p75"],
        "to_p25_pct": round((caliber["p25"] - current) / current * 100, 1),
        "to_p50_pct": round((caliber["p50"] - current) / current * 100, 1),
        "to_p75_pct": round((caliber["p75"] - current) / current * 100, 1),
    }


def _problems(
    target: dict[str, Any],
    table: dict[str, float],
    calibers: list[dict[str, Any]],
    recommended: dict[str, Any] | None,
    stance: dict[str, Any] | None,
    sample_map: dict[str, dict[str, Any]],
) -> list[dict[str, str]]:
    problems: list[dict[str, str]] = []
    if target["city"] not in table:
        problems.append(
            {
                "code": "B-CITY",
                "severity": "阻断",
                "anchor": target["city"],
                "detail": f"目标城市 {target['city']} 不在城市系数表内，无法折算",
                "basis": "跨城对标必须先有城市系数",
                "token": "城市系数缺失",
            }
        )
    if recommended is None:
        problems.append(
            {
                "code": "B-NO-SAMPLE",
                "severity": "阻断",
                "anchor": "ALL",
                "detail": "三个口径都没有可用样本，分位无法核算",
                "basis": "分位只能由程序在可用样本上计算",
                "token": "无可比样本",
            }
        )
    else:
        first = calibers[0]
        if recommended["code"] != "A" and first["n"] < MIN_SAMPLES:
            problems.append(
                {
                    "code": "R-SMALL",
                    "severity": "提醒",
                    "anchor": first["label"],
                    "detail": (
                        f"口径 {first['label']} 仅 {first['n']} 条样本，"
                        f"低于 {MIN_SAMPLES} 条下限，已改用 {recommended['label']}"
                    ),
                    "basis": "小样本分位不稳定，只作参考",
                    "token": "口径样本不足",
                }
            )
    if target["package_gap"] > PACKAGE_TOLERANCE:
        problems.append(
            {
                "code": "R-PACKAGE",
                "severity": "提醒",
                "anchor": "PACKAGE",
                "detail": (
                    f"申报年包 {target['current_annual']} 万元与月薪折算值 "
                    f"{target['computed_annual']} 万元相差 {target['package_gap']} 万元"
                ),
                "basis": "月薪×（12+年终月数）应与申报年包一致，容差 0.5 万元",
                "token": "年包口径不一致",
            }
        )
    if stance is not None and stance["label"] == "低于 P25":
        problems.append(
            {
                "code": "R-BELOW",
                "severity": "提醒",
                "anchor": "P25",
                "detail": (
                    f"当前年包 {target['current_annual']} 万元低于 P25 "
                    f"{stance['p25']} 万元"
                ),
                "basis": "低于市场四分之一分位存在保留风险",
                "token": "低于 P25",
            }
        )
    if stance is not None and stance["label"] == "高于 P75":
        problems.append(
            {
                "code": "R-ABOVE",
                "severity": "提醒",
                "anchor": "P75",
                "detail": (
                    f"当前年包 {target['current_annual']} 万元高于 P75 "
                    f"{stance['p75']} 万元"
                ),
                "basis": "高于四分之三分位时涨幅空间有限",
                "token": "高于 P75",
            }
        )
    if recommended is not None:
        stale = [
            sample_id
            for sample_id in recommended["sample_ids"]
            if sample_map[sample_id]["age_days"] > STALE_SAMPLE_DAYS
        ]
        if stale:
            problems.append(
                {
                    "code": "R-STALE",
                    "severity": "提醒",
                    "anchor": ",".join(stale),
                    "detail": f"{len(stale)} 条样本超过 180 天：" + "、".join(stale),
                    "basis": "薪酬数据时效性强，超半年样本只作参考",
                    "token": "样本待更新",
                }
            )
    return problems


def build_facts(case: dict[str, Any]) -> dict[str, Any]:
    facts = case.get("facts")
    if not isinstance(facts, dict):
        raise FactsError("facts must be an object")
    as_of = _date(_require(facts, "as_of", "facts"), "facts.as_of")
    table = _cities(_require(facts, "cities", "facts"))
    target = _target(_require(facts, "target", "facts"))
    raw_samples = _require(facts, "samples", "facts")
    if not isinstance(raw_samples, list) or len(raw_samples) > 60:
        raise FactsError("facts.samples must be an array of at most 60 items")
    samples = [_sample(raw, index, as_of, table) for index, raw in enumerate(raw_samples)]
    ids = [sample["sample_id"] for sample in samples]
    if len(set(ids)) != len(ids):
        raise FactsError("sample_id must be unique")

    target_coefficient = table.get(target["city"])
    eligible: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    for sample in samples:
        reason = _exclusion(sample, target, table)
        if target_coefficient is None or sample["coefficient"] is None:
            normalized = sample["annual_package"]
        else:
            normalized = round(
                sample["annual_package"] * target_coefficient / sample["coefficient"], 1
            )
        overlap = [word for word in target["duty_keywords"] if word in sample["responsibilities"]]
        enriched = {**sample, "normalized": normalized, "overlap_terms": overlap}
        if reason is None:
            eligible.append(enriched)
        else:
            code, detail = reason
            excluded.append(
                {
                    **enriched,
                    "exclude_code": code,
                    "exclude_label": EXCLUDE_LABELS[code],
                    "exclude_reason": detail,
                }
            )

    calibers = [_caliber(spec, eligible, target) for spec in CALIBERS]
    sufficient = [caliber for caliber in calibers if caliber["sufficient"]]
    if sufficient:
        recommended = sufficient[0]
    elif any(caliber["n"] for caliber in calibers):
        recommended = max(calibers, key=lambda caliber: (caliber["n"], caliber["code"]))
    else:
        recommended = None
    stance = _stance(target, recommended) if recommended is not None else None
    sample_map = {sample["sample_id"]: sample for sample in samples}
    problems = _problems(target, table, calibers, recommended, stance, sample_map)

    by_code: dict[str, int] = {}
    for problem in problems:
        by_code[problem["code"]] = by_code.get(problem["code"], 0) + 1
    counts = {
        "samples": len(samples),
        "eligible": len(eligible),
        "excluded": len(excluded),
        "caliber_a_n": calibers[0]["n"],
        "caliber_b_n": calibers[1]["n"],
        "caliber_c_n": calibers[2]["n"],
        "recommended_n": recommended["n"] if recommended is not None else 0,
        "duty_keywords": len(target["duty_keywords"]),
        "problems": len(problems),
        "blocking": sum(1 for item in problems if item["severity"] == "阻断"),
        "reminders": sum(1 for item in problems if item["severity"] == "提醒"),
        "by_code": by_code,
    }
    return {
        "as_of": as_of.isoformat(),
        "target": target,
        "table": table,
        "samples": samples,
        "eligible": eligible,
        "excluded": excluded,
        "calibers": calibers,
        "recommended": recommended,
        "stance": stance,
        "problems": problems,
        "counts": counts,
    }
