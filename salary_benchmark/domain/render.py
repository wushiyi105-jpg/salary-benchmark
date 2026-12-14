"""Markdown rendering for the salary percentile statement."""
from __future__ import annotations

from typing import Any

from salary_benchmark.domain.spec import ARTIFACT_KIND


def _cell(value: Any) -> str:
    text = str(value).replace("|", "/").replace("\n", " ").strip()
    return text or "-"


def _num(value: Any) -> str:
    return "-" if value is None else f"{float(value):.1f}"


def render_sheet(
    case: dict[str, Any],
    facts: dict[str, Any],
    output: dict[str, Any],
    gate: dict[str, Any],
    digests: dict[str, str],
) -> str:
    target = facts["target"]
    counts = facts["counts"]
    stance = facts["stance"]
    recommended = facts["recommended"]
    lines: list[str] = []
    lines.append(f"# {case['title']} · {ARTIFACT_KIND}")
    lines.append("")
    lines.append(f"- 说明编号：`{digests['review_id']}`")
    lines.append(
        f"- 目标岗位：{target['title']}（{target['position_id']}）· "
        f"{target['job_family']} · {target['level']} · {target['city']}"
    )
    lines.append(f"- 评估日期：{facts['as_of']}")
    if stance is not None and recommended is not None:
        lines.append(
            f"- 样本 {counts['samples']} 条（可用 {counts['eligible']}、排除 "
            f"{counts['excluded']}），采用口径 {recommended['label']}，"
            f"P25 {_num(recommended['p25'])} / P50 {_num(recommended['p50'])} / "
            f"P75 {_num(recommended['p75'])} 万元，定位 {stance['label']}"
        )
    else:
        lines.append(
            f"- 样本 {counts['samples']} 条（可用 {counts['eligible']}、排除 "
            f"{counts['excluded']}），无可用口径"
        )

    lines.append("")
    lines.append("## 1. 目标岗位与薪酬口径")
    lines.append("")
    lines.append("| 项 | 取值 |")
    lines.append("| --- | --- |")
    lines.append(f"| 岗位编号 | {_cell(target['position_id'])} |")
    lines.append(f"| 岗位名称 | {_cell(target['title'])} |")
    lines.append(f"| 岗位族 | {_cell(target['job_family'])} |")
    lines.append(f"| 职级 | {_cell(target['level'])} |")
    lines.append(f"| 基准城市 | {_cell(target['city'])} |")
    lines.append(f"| 当前年包 | {target['current_annual']:.1f} 万元 |")
    lines.append(f"| 月基本薪 | {target['monthly_base']:.1f} 万元 |")
    lines.append(f"| 年终月数 | {target['bonus_months']:.1f} 月 |")
    lines.append(f"| 月薪折算年包 | {target['computed_annual']:.1f} 万元 |")
    lines.append(f"| 申报差额 | {target['package_gap']:.1f} 万元 |")
    lines.append("")
    lines.append("岗位职责：" + "；".join(target["responsibilities"]))
    lines.append("")
    lines.append("职责关键词（用于判断职责重合）：" + "、".join(target["duty_keywords"]))

    lines.append("")
    lines.append("## 2. 城市系数与折算规则")
    lines.append("")
    lines.append("| 城市 | 城市系数 |")
    lines.append("| --- | --- |")
    for city, coefficient in facts["table"].items():
        lines.append(f"| {_cell(city)} | {coefficient} |")
    lines.append("")
    lines.append(
        "折算规则：样本折算年包 = 样本年包 × 目标城市系数 ÷ 样本城市系数，保留一位小数；"
        "同一职级内按更新时间分档加权（90 天内 1.0、180 天内 0.8、365 天内 0.6）。"
    )

    lines.append("")
    lines.append("## 3. 对标样本池")
    lines.append("")
    lines.append("| 样本 | 城市 | 职级 | 原年包 | 折算年包 | 权重 | 距今 | 职责重合词 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for sample in facts["eligible"]:
        lines.append(
            f"| {_cell(sample['sample_id'])} | {_cell(sample['city'])} | "
            f"{_cell(sample['level'])} | {sample['annual_package']:.1f} | "
            f"{sample['normalized']:.1f} | {sample['weight']} | {sample['age_days']} 天 | "
            f"{_cell('、'.join(sample['overlap_terms']))} |"
        )
    if facts["excluded"]:
        lines.append("")
        lines.append("排除样本：")
        lines.append("")
        lines.append("| 样本 | 排除类型 | 原因 |")
        lines.append("| --- | --- | --- |")
        for sample in facts["excluded"]:
            lines.append(
                f"| {_cell(sample['sample_id'])} | {_cell(sample['exclude_label'])} | "
                f"{_cell(sample['exclude_reason'])} |"
            )

    lines.append("")
    lines.append("## 4. 三口径分位核算")
    lines.append("")
    lines.append("| 口径 | 范围 | 样本数 | P25 | P50 | P75 | 样本量 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")
    for caliber in facts["calibers"]:
        level = "充足" if caliber["sufficient"] else "不足"
        lines.append(
            f"| {_cell(caliber['label'])} | {_cell(caliber['scope'])} | {caliber['n']} | "
            f"{_num(caliber['p25'])} | {_num(caliber['p50'])} | {_num(caliber['p75'])} | "
            f"{level} |"
        )

    lines.append("")
    lines.append("## 5. 推荐口径与分位定位")
    lines.append("")
    if recommended is not None and stance is not None:
        lines.append(f"- 采用口径：{recommended['label']}（样本 {recommended['n']} 条）")
        lines.append(
            f"- 分位：P25 {_num(recommended['p25'])} 万元、"
            f"P50 {_num(recommended['p50'])} 万元、P75 {_num(recommended['p75'])} 万元"
        )
        lines.append(
            f"- 当前年包 {target['current_annual']:.1f} 万元，定位：{stance['label']}"
        )
        lines.append(
            f"- 距 P25 {stance['to_p25_pct']:.1f}%，距 P50 {stance['to_p50_pct']:.1f}%，"
            f"距 P75 {stance['to_p75_pct']:.1f}%"
        )
    else:
        lines.append("- 三个口径均无可用样本，分位无法核算（阻断）。")

    lines.append("")
    lines.append("## 6. 薪酬分位对照说明")
    lines.append("")
    lines.append(output["summary"])
    lines.append("")
    lines.append("### 6.1 样本可比性对照")
    lines.append("")
    lines.append("| 样本 | 可比性说明 | 职责原文引文 |")
    lines.append("| --- | --- | --- |")
    for item in output["sample_rows"]:
        lines.append(
            f"| {_cell(item['sample_id'])} | {_cell(item['comparability'])} | "
            f"{_cell(item['quote'])} |"
        )
    lines.append("")
    lines.append("### 6.2 排除样本与原因")
    lines.append("")
    if output["excluded"]:
        lines.append("| 样本 | 不可比原因 |")
        lines.append("| --- | --- |")
        for item in output["excluded"]:
            lines.append(f"| {_cell(item['sample_id'])} | {_cell(item['reason'])} |")
    else:
        lines.append("- 无排除样本")
    lines.append("")
    lines.append("### 6.3 定位与涨幅空间")
    lines.append("")
    for item in output["positioning"]:
        lines.append(f"- {item}")
    lines.append("")
    lines.append("### 6.4 风险提示")
    lines.append("")
    for item in output["risks"]:
        lines.append(f"- {item}")

    lines.append("")
    lines.append("## 7. 待确认清单")
    lines.append("")
    for item in output["checks"]:
        lines.append(f"- [ ] {item}")

    lines.append("")
    lines.append("## 8. 来源与摘要")
    lines.append("")
    lines.append(
        f"门禁 {gate['checks_count']} 项，"
        f"通过 {gate['checks_count'] - len(gate['failed'])} 项，失败 {len(gate['failed'])} 项。"
    )
    if gate["failed"]:
        lines.append("未通过：" + "、".join(gate["failed"]))
    lines.append("")
    for source in case.get("sources", []):
        lines.append(f"- {source.get('name')}（{source.get('version')}）")
    lines.append("")
    lines.append(f"- 输入摘要：`{digests['input_sha256']}`")
    lines.append(f"- 事实摘要：`{digests['facts_sha256']}`")
    original_sha = digests.get("original_output_sha256")
    if original_sha:
        lines.append(f"- 原模型稿摘要：`{original_sha}`")
    model_sha = digests.get("model_output_sha256")
    if model_sha:
        lines.append(f"- 模型输出摘要：`{model_sha}`")
    lines.append(f"- 成稿摘要：`{digests['final_sha256']}`")
    lines.append(f"- 说明编号：`{digests['review_id']}`")
    lines.append("")
    lines.append("> 城市折算、加权分位、样本量判断与涨幅差由程序确定性计算；")
    lines.append("> 模型只解释样本可比性、说明排除原因并组织定位叙述，不得改写数字。")
    return "\n".join(lines) + "\n"
