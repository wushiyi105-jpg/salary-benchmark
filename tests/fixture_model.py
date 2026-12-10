"""Build a gate-passing synthetic statement from deterministic facts."""
from __future__ import annotations

from typing import Any


def valid_output(facts: dict[str, Any]) -> dict[str, Any]:
    target = facts["target"]
    recommended = facts["recommended"]
    stance = facts["stance"]
    counts = facts["counts"]
    sample_map = {sample["sample_id"]: sample for sample in facts["eligible"]}

    rows = []
    for sample_id in recommended["sample_ids"]:
        sample = sample_map[sample_id]
        anchor = sample["overlap_terms"][0] if sample["overlap_terms"] else "同职级职责"
        rows.append(
            {
                "sample_id": sample_id,
                "comparability": (
                    f"{sample['city']} 的 {sample['level']} 样本，按城市系数折算为 "
                    f"{sample['normalized']:.1f} 万元，职责涉及{anchor}，与目标岗位可直接对照。"
                ),
                "quote": sample["responsibilities"],
            }
        )

    excluded = [
        {
            "sample_id": sample["sample_id"],
            "reason": f"程序判定{sample['exclude_label']}：{sample['exclude_reason']}",
        }
        for sample in facts["excluded"]
    ]

    positioning = [
        (
            f"当前年包 {target['current_annual']:.1f} 万元落在「{stance['label']}」，"
            f"推荐口径 P50 为 {recommended['p50']:.1f} 万元，距 P50 "
            f"{stance['to_p50_pct']:.1f}%，涨幅空间主要来自回到中位。"
        ),
        (
            f"P25 {recommended['p25']:.1f} 万元与 P75 {recommended['p75']:.1f} 万元"
            f"构成本岗位可比区间，采用口径 {recommended['label']}，样本 "
            f"{recommended['n']} 条。"
        ),
        (
            "涨幅按同职级跨城折算口径测算，未包含股权与补贴；"
            "P50 与 P75 之间的差距需结合预算再评估。"
        ),
    ]

    checks = [
        "与 HR 确认年包口径是否含年终奖与补贴，核对申报值与月薪折算值的差额。",
        f"核实 {recommended['n']} 条样本的职级映射，确认 P6 与内部职级是否一一对应。",
        "复核 2026-05-20 的样本时效，必要时用本季度数据替换后再测算。",
    ]

    risks = [
        "当前年包低于 P25，核心岗位存在保留风险，需同步准备调薪预算与沟通口径。",
        "同城同级口径样本不足，若只用同城样本会低估或高估分位。",
        "部分样本年包含股权，折算后仍可能高估可比区间上限。",
    ]

    tokens = "、".join(problem["token"] for problem in facts["problems"])
    summary = (
        f"本次对标 {target['title']}（{target['city']} {target['level']}），"
        f"采用口径：{recommended['label']}，样本 {counts['recommended_n']} 条，"
        f"P25 {recommended['p25']:.1f} 万元、P50 {recommended['p50']:.1f} 万元、"
        f"P75 {recommended['p75']:.1f} 万元。"
        f"当前年包 {target['current_annual']:.1f} 万元，定位：{stance['label']}，"
        f"距 P50 {stance['to_p50_pct']:.1f}%，距 P75 {stance['to_p75_pct']:.1f}%。"
        f"程序提示：{tokens}。"
        "样本可比性与排除原因已逐条列明，预算与调薪方案仍需用人部门与 HR 确认。"
    )
    return {
        "summary": summary,
        "sample_rows": rows,
        "excluded": excluded,
        "positioning": positioning,
        "checks": checks,
        "risks": risks,
    }
