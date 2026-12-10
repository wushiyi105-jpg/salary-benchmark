"""Deterministic facts tests: normalisation, weights, percentiles and problems."""
from __future__ import annotations

import copy
from typing import Any

import pytest

from salary_benchmark.domain.facts import FactsError, build_facts
from tests.conftest import sample_case


def base_case() -> dict[str, Any]:
    return copy.deepcopy(sample_case())


def test_sample_is_synthetic_and_complete() -> None:
    case = base_case()
    assert case["case_id"] == "salary-benchmark-synthetic-001"
    assert case["facts"]["synthetic"] is True
    assert len(case["facts"]["samples"]) == 12


def test_calibers_and_percentiles() -> None:
    facts = build_facts(base_case())
    codes = [caliber["code"] for caliber in facts["calibers"]]
    assert codes == ["A", "B", "C"]
    first, second, third = facts["calibers"]
    assert (first["n"], second["n"], third["n"]) == (4, 7, 9)
    assert first["sufficient"] is False
    assert second["sufficient"] is True
    assert (second["p25"], second["p50"], second["p75"]) == (26.0, 28.0, 28.8)
    assert facts["recommended"]["code"] == "B"


def test_stance_and_gaps() -> None:
    facts = build_facts(base_case())
    stance = facts["stance"]
    assert stance is not None
    assert stance["label"] == "低于 P25"
    assert stance["to_p25_pct"] == 4.0
    assert stance["to_p50_pct"] == 12.0
    assert stance["to_p75_pct"] == 15.2


def test_city_normalisation_and_weights() -> None:
    facts = build_facts(base_case())
    by_id = {sample["sample_id"]: sample for sample in facts["eligible"]}
    assert by_id["S-05"]["normalized"] == 28.7
    assert by_id["S-06"]["normalized"] == 28.8
    assert by_id["S-07"]["normalized"] == 26.1
    assert by_id["S-09"]["normalized"] == 46.0
    assert by_id["S-01"]["weight"] == 1.0
    assert by_id["S-03"]["weight"] == 0.8
    assert by_id["S-04"]["weight"] == 0.6
    assert by_id["S-04"]["age_days"] == 205


def test_exclusions_have_codes() -> None:
    facts = build_facts(base_case())
    codes = {sample["sample_id"]: sample["exclude_code"] for sample in facts["excluded"]}
    assert codes == {"S-10": "FAMILY", "S-11": "STALE", "S-12": "RANGE"}
    assert facts["counts"]["eligible"] == 9


def test_problems_are_reminders_only() -> None:
    facts = build_facts(base_case())
    codes = [problem["code"] for problem in facts["problems"]]
    assert codes == ["R-SMALL", "R-PACKAGE", "R-BELOW", "R-STALE"]
    assert facts["counts"]["blocking"] == 0
    assert facts["counts"]["reminders"] == 4


def test_counts_and_overlap_terms() -> None:
    facts = build_facts(base_case())
    counts = facts["counts"]
    assert counts["samples"] == 12
    assert counts["recommended_n"] == 7
    assert counts["duty_keywords"] == 5
    by_id = {sample["sample_id"]: sample for sample in facts["eligible"]}
    assert by_id["S-01"]["overlap_terms"] == ["库存周转", "补货", "指标体系"]
    assert by_id["S-04"]["overlap_terms"] == []


def test_step_quantile_on_five_samples() -> None:
    case = base_case()
    case["facts"]["samples"] = [
        {
            "sample_id": f"S-{index}",
            "source": "合成",
            "city": "成都",
            "job_family": "数据分析",
            "level": "P6",
            "annual_package": value,
            "responsibilities": "负责库存周转分析",
            "updated_at": "2026-11-01",
        }
        for index, value in enumerate([20.0, 22.0, 24.0, 26.0, 28.0], start=1)
    ]
    facts = build_facts(case)
    caliber = facts["calibers"][0]
    assert caliber["n"] == 5
    assert caliber["sufficient"] is True
    assert (caliber["p25"], caliber["p50"], caliber["p75"]) == (22.0, 24.0, 26.0)


def test_missing_target_city_is_blocking() -> None:
    case = base_case()
    case["facts"]["target"]["city"] = "重庆"
    facts = build_facts(case)
    codes = [problem["code"] for problem in facts["problems"]]
    assert "B-CITY" in codes
    assert facts["counts"]["blocking"] == 1
    assert facts["recommended"]["code"] == "B"


def test_no_eligible_sample_is_blocking() -> None:
    case = base_case()
    for sample in case["facts"]["samples"]:
        sample["job_family"] = "数据工程"
    facts = build_facts(case)
    assert facts["recommended"] is None
    assert facts["stance"] is None
    assert facts["problems"][0]["code"] == "B-NO-SAMPLE"


def test_package_gap_within_tolerance() -> None:
    case = base_case()
    case["facts"]["target"]["current_annual"] = 26.1
    facts = build_facts(case)
    codes = [problem["code"] for problem in facts["problems"]]
    assert "R-PACKAGE" not in codes
    assert facts["target"]["package_gap"] == 0.0
    assert facts["stance"]["label"] == "P25-P50"


def test_duplicate_sample_id_is_rejected() -> None:
    case = base_case()
    samples = case["facts"]["samples"]
    samples[1]["sample_id"] = samples[0]["sample_id"]
    with pytest.raises(FactsError, match="unique"):
        build_facts(case)


def test_unknown_level_is_rejected() -> None:
    case = base_case()
    case["facts"]["samples"][0]["level"] = "P9"
    with pytest.raises(FactsError, match="one of"):
        build_facts(case)


def test_future_updated_at_is_rejected() -> None:
    case = base_case()
    case["facts"]["samples"][0]["updated_at"] = "2027-01-01"
    with pytest.raises(FactsError, match="later"):
        build_facts(case)


@pytest.mark.parametrize("field", ["cities", "target", "samples"])
def test_missing_fact_group_is_rejected(field: str) -> None:
    case = base_case()
    case["facts"].pop(field)
    with pytest.raises(FactsError, match=field):
        build_facts(case)
