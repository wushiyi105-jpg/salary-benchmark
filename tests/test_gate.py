"""Gate tests: every one of the 20 checks must fail on a targeted mutation."""
from __future__ import annotations

import copy
from typing import Any

import pytest

from salary_benchmark.domain.facts import build_facts
from salary_benchmark.domain.gate import check_output
from tests.conftest import sample_case
from tests.fixture_model import valid_output


def base() -> tuple[dict[str, Any], dict[str, Any]]:
    facts = build_facts(copy.deepcopy(sample_case()))
    return facts, valid_output(facts)


def blocking_base() -> tuple[dict[str, Any], dict[str, Any]]:
    case = copy.deepcopy(sample_case())
    case["facts"]["target"]["city"] = "重庆"
    facts = build_facts(case)
    return facts, valid_output(facts)


def test_all_checks_pass_on_fixture() -> None:
    facts, output = base()
    gate = check_output(output, facts)
    assert gate["passed"] is True, gate["failed"]
    assert gate["checks_count"] == 20
    assert [item["id"] for item in gate["checks"]][:3] == ["G1-1", "G1-2", "G1-3"]


def test_g1_1_summary_length() -> None:
    facts, output = base()
    output["summary"] = "太短"
    assert "G1-1" in check_output(output, facts)["failed"]


def test_g1_2_sample_rows_structure() -> None:
    facts, output = base()
    output["sample_rows"][0]["extra"] = 1
    assert "G1-2" in check_output(output, facts)["failed"]


def test_g1_3_excluded_structure() -> None:
    facts, output = base()
    output["excluded"][0]["reason"] = "太短"
    assert "G1-3" in check_output(output, facts)["failed"]


def test_g1_4_positioning_count() -> None:
    facts, output = base()
    output["positioning"] = output["positioning"][:2]
    assert "G1-4" in check_output(output, facts)["failed"]


def test_g1_5_checks_count() -> None:
    facts, output = base()
    output["checks"] = output["checks"][:1]
    assert "G1-5" in check_output(output, facts)["failed"]


def test_g1_6_risks_count() -> None:
    facts, output = base()
    output["risks"] = output["risks"][:1]
    assert "G1-6" in check_output(output, facts)["failed"]


def test_g2_1_blocking_issue_unanswered() -> None:
    facts, output = blocking_base()
    output["summary"] = output["summary"].replace("城市系数缺失", "")
    assert "G2-1" in check_output(output, facts)["failed"]


def test_g2_2_recommended_sample_without_row() -> None:
    facts, output = base()
    output["sample_rows"] = output["sample_rows"][1:]
    assert "G2-2" in check_output(output, facts)["failed"]


def test_g2_3_excluded_sample_missing() -> None:
    facts, output = base()
    output["excluded"] = [item for item in output["excluded"] if item["sample_id"] != "S-11"]
    assert "G2-3" in check_output(output, facts)["failed"]


def test_g2_4_other_caliber_percentile_mixed_in() -> None:
    facts, output = base()
    output["summary"] = output["summary"] + "（同城口径参考 P25 24.0 万元）"
    assert "G2-4" in check_output(output, facts)["failed"]


def test_g3_1_percentile_mismatch() -> None:
    facts, output = base()
    output["summary"] = output["summary"].replace("P50 28.0 万元", "P50 29.0 万元")
    assert "G3-1" in check_output(output, facts)["failed"]


def test_g3_2_caliber_or_sample_count_mismatch() -> None:
    facts, output = base()
    output["summary"] = output["summary"].replace(
        "采用口径：B-同级跨城折算", "采用口径：A-同城同级"
    )
    assert "G3-2" in check_output(output, facts)["failed"]
    facts, output = base()
    output["summary"] = output["summary"].replace("样本 7 条", "样本 9 条")
    assert "G3-2" in check_output(output, facts)["failed"]


def test_g3_3_current_package_or_position_mismatch() -> None:
    facts, output = base()
    output["summary"] = output["summary"].replace("当前年包 25.0 万元", "当前年包 26.5 万元")
    assert "G3-3" in check_output(output, facts)["failed"]


def test_g3_4_gap_mismatch() -> None:
    facts, output = base()
    output["summary"] = output["summary"].replace("距 P50 12.0%", "距 P50 13.0%")
    assert "G3-4" in check_output(output, facts)["failed"]


def test_g4_1_sample_outside_recommended_caliber() -> None:
    facts, output = base()
    output["sample_rows"][0]["sample_id"] = "S-08"
    assert "G4-1" in check_output(output, facts)["failed"]


def test_g4_2_paraphrased_quote() -> None:
    facts, output = base()
    output["sample_rows"][0]["quote"] = "负责搭建数据中台与数据治理体系"
    assert "G4-2" in check_output(output, facts)["failed"]


def test_g5_1_check_without_action() -> None:
    facts, output = base()
    output["checks"][0] = "关注后续招聘节奏与预算审批进展"
    assert "G5-1" in check_output(output, facts)["failed"]


def test_g6_1_comparability_without_anchor() -> None:
    facts, output = base()
    output["sample_rows"][0]["comparability"] = (
        "整体薪酬水平较为接近，具备参考价值，可用于预算讨论。"
    )
    assert "G6-1" in check_output(output, facts)["failed"]


def test_g6_2_positioning_without_number() -> None:
    facts, output = base()
    output["positioning"][0] = "整体定位处于区间下沿，后续需要结合预算与内部公平性再判断。"
    assert "G6-2" in check_output(output, facts)["failed"]


def test_g7_1_forbidden_phrase() -> None:
    facts, output = base()
    output["positioning"][0] = output["positioning"][0] + "保证涨薪"
    assert "G7-1" in check_output(output, facts)["failed"]


@pytest.mark.parametrize(
    "check_id",
    [
        "G1-1",
        "G1-2",
        "G1-3",
        "G1-4",
        "G1-5",
        "G1-6",
        "G2-1",
        "G2-2",
        "G2-3",
        "G2-4",
        "G3-1",
        "G3-2",
        "G3-3",
        "G3-4",
        "G4-1",
        "G4-2",
        "G5-1",
        "G6-1",
        "G6-2",
        "G7-1",
    ],
)
def test_gate_ids_are_unique_and_stable(check_id: str) -> None:
    facts, output = base()
    ids = [item["id"] for item in check_output(output, facts)["checks"]]
    assert ids.count(check_id) == 1
