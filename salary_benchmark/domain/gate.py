"""Seven families of gates that verify the model statement against program facts."""
from __future__ import annotations

from typing import Any

from salary_benchmark.domain.spec import (
    CONFIRM_WORDS,
    EXCLUDED_KEYS,
    FORBIDDEN_PHRASES,
    LIMITS,
    SAMPLE_KEYS,
)


def _texts(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _check(checks: list[dict[str, Any]], cid: str, name: str, ok: bool, detail: str = "") -> None:
    checks.append({"id": cid, "name": name, "ok": bool(ok), "detail": detail})


def _list(output: dict[str, Any], key: str) -> list[Any]:
    value = output.get(key)
    return value if isinstance(value, list) else []


def _num(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}"


def check_output(output: dict[str, Any], facts: dict[str, Any]) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    counts = facts["counts"]
    target = facts["target"]
    recommended = facts["recommended"]
    stance = facts["stance"]
    summary = _texts(output.get("summary")).strip()
    rows = _list(output, "sample_rows")
    excluded_rows = _list(output, "excluded")
    positioning = _list(output, "positioning")
    confirm_rows = _list(output, "checks")
    risks = _list(output, "risks")

    # G1 structure
    _check(
        checks,
        "G1-1",
        "summary 长度",
        LIMITS["summary_min"] <= len(summary) <= LIMITS["summary_max"],
        f"len={len(summary)}",
    )
    rows_ok = LIMITS["rows_min"] <= len(rows) <= LIMITS["rows_max"]
    rows_detail = f"items={len(rows)}"
    for item in rows:
        if not isinstance(item, dict) or set(item) != set(SAMPLE_KEYS):
            rows_ok = False
            rows_detail = "bad sample keys"
            break
        if not _texts(item.get("sample_id")).strip():
            rows_ok = False
            rows_detail = "empty sample_id"
            break
        comparability = _texts(item.get("comparability")).strip()
        if not (LIMITS["comparability_min"] <= len(comparability)
                <= LIMITS["comparability_max"]):
            rows_ok = False
            rows_detail = f"comparability len={len(comparability)}"
            break
        quote = _texts(item.get("quote")).strip()
        if not (LIMITS["quote_min"] <= len(quote) <= LIMITS["quote_max"]):
            rows_ok = False
            rows_detail = f"quote len={len(quote)}"
            break
    _check(checks, "G1-2", "sample_rows 结构", rows_ok, rows_detail)
    excluded_ok = len(excluded_rows) <= LIMITS["excluded_max"]
    excluded_detail = f"items={len(excluded_rows)}"
    for item in excluded_rows:
        if not isinstance(item, dict) or set(item) != set(EXCLUDED_KEYS):
            excluded_ok = False
            excluded_detail = "bad excluded keys"
            break
        reason = _texts(item.get("reason")).strip()
        if not (LIMITS["excluded_reason_min"] <= len(reason)
                <= LIMITS["excluded_reason_max"]):
            excluded_ok = False
            excluded_detail = f"reason len={len(reason)}"
            break
        if not _texts(item.get("sample_id")).strip():
            excluded_ok = False
            excluded_detail = "empty excluded sample_id"
            break
    _check(checks, "G1-3", "excluded 结构", excluded_ok, excluded_detail)
    positioning_ok = LIMITS["positioning_min"] <= len(positioning) <= LIMITS["positioning_max"]
    positioning_detail = f"items={len(positioning)}"
    for item in positioning:
        if not isinstance(item, str):
            positioning_ok = False
            positioning_detail = "non-string positioning"
            break
        text = item.strip()
        if not (LIMITS["positioning_text_min"] <= len(text)
                <= LIMITS["positioning_text_max"]):
            positioning_ok = False
            positioning_detail = f"positioning len={len(text)}"
            break
    _check(checks, "G1-4", "positioning 结构", positioning_ok, positioning_detail)
    confirm_ok = LIMITS["check_min"] <= len(confirm_rows) <= LIMITS["check_max"]
    confirm_detail = f"items={len(confirm_rows)}"
    for item in confirm_rows:
        if not isinstance(item, str):
            confirm_ok = False
            confirm_detail = "non-string check"
            break
        text = item.strip()
        if not (LIMITS["check_text_min"] <= len(text) <= LIMITS["check_text_max"]):
            confirm_ok = False
            confirm_detail = f"check len={len(text)}"
            break
    _check(checks, "G1-5", "checks 结构", confirm_ok, confirm_detail)
    _check(
        checks,
        "G1-6",
        "risks 结构",
        LIMITS["risk_min"] <= len(risks) <= LIMITS["risk_max"]
        and all(
            isinstance(item, str)
            and LIMITS["risk_text_min"] <= len(item.strip()) <= LIMITS["risk_text_max"]
            for item in risks
        ),
        f"items={len(risks)}",
    )

    # G2 coverage
    excluded_blob = " ".join(
        _texts(item.get("reason")) for item in excluded_rows if isinstance(item, dict)
    )
    blob = summary + " " + excluded_blob + " " + " ".join(_texts(item) for item in risks)
    missing_blocking = [
        problem["code"]
        for problem in facts["problems"]
        if problem["severity"] == "阻断" and problem["token"] not in blob
    ]
    _check(checks, "G2-1", "阻断问题全覆盖", not missing_blocking, ",".join(missing_blocking))
    row_ids = {
        _texts(item.get("sample_id")).strip() for item in rows if isinstance(item, dict)
    }
    recommended_ids = set(recommended["sample_ids"]) if recommended else set()
    missing_rows = sorted(recommended_ids - row_ids)
    _check(checks, "G2-2", "推荐口径样本全覆盖", not missing_rows, ",".join(missing_rows))
    excluded_ids = {sample["sample_id"] for sample in facts["excluded"]}
    listed_ids = {
        _texts(item.get("sample_id")).strip()
        for item in excluded_rows
        if isinstance(item, dict)
    }
    missing_excluded = sorted(excluded_ids - listed_ids)
    _check(checks, "G2-3", "排除样本全覆盖", not missing_excluded, ",".join(missing_excluded))
    mixed: list[str] = []
    if recommended is not None:
        for caliber in facts["calibers"]:
            if caliber["code"] == recommended["code"] or not caliber["n"]:
                continue
            for key in ("p25", "p50", "p75"):
                value = caliber[key]
                if value is None or value == recommended[key]:
                    continue
                needle = f"{key.upper()} {value:.1f} 万元"
                if needle in summary:
                    mixed.append(f"{caliber['code']}:{needle}")
    _check(checks, "G2-4", "不得混用其他口径分位", not mixed, ",".join(mixed))

    # G3 numbers
    if recommended is None:
        percentiles = False
        percentiles_detail = "no recommended caliber"
    else:
        p25 = f"P25 {_num(recommended['p25'])} 万元"
        p50 = f"P50 {_num(recommended['p50'])} 万元"
        p75 = f"P75 {_num(recommended['p75'])} 万元"
        percentiles = p25 in summary and p50 in summary and p75 in summary
        percentiles_detail = f"expect {p25} / {p50} / {p75}"
    _check(checks, "G3-1", "summary 分位照抄", percentiles, percentiles_detail)
    caliber_sentence = f"采用口径：{recommended['label']}" if recommended else "采用口径："
    sample_sentence = f"样本 {counts['recommended_n']} 条"
    _check(
        checks,
        "G3-2",
        "summary 口径与样本数",
        caliber_sentence in summary and sample_sentence in summary,
        f"expect {caliber_sentence} / {sample_sentence}",
    )
    current_sentence = f"当前年包 {target['current_annual']:.1f} 万元"
    position_sentence = "定位：" + (stance["label"] if stance else "")
    _check(
        checks,
        "G3-3",
        "summary 年包与定位",
        current_sentence in summary and stance is not None and position_sentence in summary,
        f"expect {current_sentence} / {position_sentence}",
    )
    gap_sentence = f"距 P50 {stance['to_p50_pct']:.1f}%" if stance else "距 P50"
    _check(checks, "G3-4", "summary 涨幅差照抄", gap_sentence in summary, f"expect {gap_sentence}")

    # G4 evidence fidelity
    stray = sorted(row_ids - recommended_ids)
    _check(checks, "G4-1", "样本编号须属于推荐口径", not stray, ",".join(stray))
    sample_map = {sample["sample_id"]: sample for sample in facts["eligible"]}
    bad_quote = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        sample_id = _texts(item.get("sample_id")).strip()
        sample = sample_map.get(sample_id)
        quote = _texts(item.get("quote")).strip()
        if sample is None or quote not in sample["responsibilities"]:
            bad_quote.append(sample_id or "unknown")
    _check(checks, "G4-2", "引文须为职责原文", not bad_quote, ",".join(bad_quote))

    # G5 actionable
    confirm_bad = [
        str(index + 1)
        for index, item in enumerate(confirm_rows)
        if isinstance(item, str) and not any(word in item for word in CONFIRM_WORDS)
    ]
    _check(checks, "G5-1", "待确认事项须含确认动作", not confirm_bad, ",".join(confirm_bad))

    # G6 anchoring
    anchor_bad = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        sample = sample_map.get(_texts(item.get("sample_id")).strip())
        text = _texts(item.get("comparability"))
        if sample is None:
            anchor_bad.append(_texts(item.get("sample_id")).strip() or "unknown")
            continue
        anchors = [*sample["overlap_terms"], sample["city"], sample["level"], "折算"]
        if not any(anchor in text for anchor in anchors):
            anchor_bad.append(sample["sample_id"])
    _check(checks, "G6-1", "可比性须有事实锚点", not anchor_bad, ",".join(anchor_bad))
    number_bad = [
        str(index + 1)
        for index, item in enumerate(positioning)
        if isinstance(item, str)
        and not any(token in item for token in ("P25", "P50", "P75", "万元", "%"))
    ]
    _check(checks, "G6-2", "定位须有数字锚点", not number_bad, ",".join(number_bad))

    # G7 forbidden
    forbid_parts = [summary, *positioning, *risks, *confirm_rows]
    forbid_blob = " ".join(_texts(item) for item in forbid_parts)
    hits_forbidden = [phrase for phrase in FORBIDDEN_PHRASES if phrase in forbid_blob]
    _check(checks, "G7-1", "禁用话术", not hits_forbidden, ",".join(hits_forbidden))

    failed = [item["id"] for item in checks if not item["ok"]]
    return {
        "passed": not failed,
        "checks": checks,
        "checks_count": len(checks),
        "failed": failed,
        "counts": {
            "sample_rows": len(rows),
            "excluded": len(excluded_rows),
            "positioning": len(positioning),
            "checks": len(confirm_rows),
            "risks": len(risks),
            "blocking": counts["blocking"],
            "reminders": counts["reminders"],
        },
    }
