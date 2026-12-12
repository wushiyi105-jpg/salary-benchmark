"""Case validation, model run, gating, assembly and persistence orchestration."""
from __future__ import annotations

import copy
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from salary_benchmark.domain.facts import FactsError
from salary_benchmark.domain.facts import build_facts as _build_facts
from salary_benchmark.domain.gate import check_output
from salary_benchmark.domain.model import (
    HttpTransport,
    ModelConfig,
    ModelOutputError,
    build_messages,
    parse_output,
)
from salary_benchmark.domain.plan import (
    PlanError,
    explain_trace,
    plan_summary,
    replay_tools,
)
from salary_benchmark.domain.plan import run_agent_plan as _run_agent_plan
from salary_benchmark.domain.render import render_sheet
from salary_benchmark.domain.spec import ARTIFACT_KIND, MODEL_TASK, OUTPUT_KEYS, SCHEMA_VERSION
from salary_benchmark.domain.store import Store
from salary_benchmark.domain.tools import TOOL_STEP_LIMIT

REQUIRED_FIELDS = ("case_id", "title", "context", "facts", "sources")


class CaseValidationError(ValueError):
    """Raised when an input case misses required facts or sources."""


class StatementNotFound(LookupError):
    """Raised when a statement id is unknown."""


class ConfirmedVersionError(RuntimeError):
    """Raised when a confirmed version is edited again."""


class EditsRejected(ValueError):
    """Raised when an edit patch touches unknown keys or breaks the schema."""


class GateFailure(RuntimeError):
    """Raised when the model output fails the deterministic gates."""

    def __init__(self, gate: dict[str, Any], review_id: str = "") -> None:
        self.gate = gate
        self.review_id = review_id
        failed = ", ".join(gate["failed"]) or "unknown"
        super().__init__(f"gate failed: {failed}")


class TamperError(RuntimeError):
    """Raised when the stored payload no longer matches its digest."""


def load_case(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise CaseValidationError("case root must be a JSON object")
    return data


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CaseValidationError(f"{field} must be a non-empty string")
    return value.strip()


def validate_case(case: dict[str, Any]) -> None:
    for field in REQUIRED_FIELDS:
        if field not in case:
            raise CaseValidationError(f"missing field: {field}")
    for field in ("case_id", "title", "context"):
        _text(case[field], field)
    facts = case["facts"]
    if not isinstance(facts, (dict, list)) or not facts:
        raise CaseValidationError("facts must be a non-empty object or array")
    sources = case["sources"]
    if not isinstance(sources, list) or not sources:
        raise CaseValidationError("sources must be a non-empty array")
    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            raise CaseValidationError(f"sources[{index}] must be an object")
        _text(source.get("name"), f"sources[{index}].name")
        _text(source.get("version"), f"sources[{index}].version")


def canonical_digest(case: dict[str, Any]) -> str:
    payload = json.dumps(case, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def digest_of(payload: Any) -> str:
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_draft(case: dict[str, Any]) -> dict[str, Any]:
    validate_case(case)
    facts = case["facts"]
    source_refs = [
        {"name": item["name"].strip(), "version": item["version"].strip()}
        for item in case["sources"]
    ]
    summary: dict[str, Any] = {
        "fact_groups": len(facts),
        "source_count": len(source_refs),
        "source_versions": sorted({item["version"] for item in source_refs}),
    }
    try:
        counted = _build_facts(case)
    except FactsError:
        counted = None
    if counted is not None:
        recommended = counted["recommended"]
        stance = counted["stance"]
        summary.update(
            {
                "samples": counted["counts"]["samples"],
                "eligible": counted["counts"]["eligible"],
                "excluded": counted["counts"]["excluded"],
                "recommended_n": counted["counts"]["recommended_n"],
                "caliber": recommended["label"] if recommended else "",
                "p50": recommended["p50"] if recommended else None,
                "position": stance["label"] if stance else "",
                "blocking": counted["counts"]["blocking"],
            }
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "case_id": case["case_id"].strip(),
        "status": "model_pending",
        "stage": "bootstrap",
        "artifact_kind": ARTIFACT_KIND,
        "model_task": MODEL_TASK,
        "input_sha256": canonical_digest(case),
        "hard_fact_summary": summary,
        "source_refs": source_refs,
        "notice": (
            "阶段 A 仅完成输入校验与草稿壳；正式结果必须由运行时模型基于上述事实和来源生成，"
            "并经 schema、数字与引用校验后由用户确认保存。"
        ),
    }


def build_facts(case: dict[str, Any]) -> dict[str, Any]:
    validate_case(case)
    return _build_facts(case)


def assemble(
    case: dict[str, Any],
    facts: dict[str, Any],
    output: dict[str, Any],
    gate: dict[str, Any],
    version: int,
    status: str,
    plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    input_sha = canonical_digest(case)
    facts_sha = digest_of(facts)
    plan_body = plan or {}
    final_sha = digest_of(
        {
            "input": input_sha,
            "facts": facts_sha,
            "output": output,
            "gate": {"passed": gate["passed"], "failed": gate["failed"]},
            "plan": plan_body,
        }
    )
    digests = {
        "input_sha256": input_sha,
        "facts_sha256": facts_sha,
        "final_sha256": final_sha,
        "review_id": "SB-" + final_sha[:12].upper(),
    }
    if plan:
        digests["plan_sha256"] = digest_of(plan)
    markdown = render_sheet(case, facts, output, gate, digests)
    recommended = facts["recommended"]
    record = {
        "review_id": digests["review_id"],
        "case_id": case["case_id"].strip(),
        "input_sha256": input_sha,
        "version": version,
        "status": status,
        "sample_count": facts["counts"]["recommended_n"],
        "p50": float(recommended["p50"]) if recommended else 0.0,
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "payload": {
            "case": case,
            "facts": facts,
            "output": output,
            "gate": gate,
            "plan": plan_body,
            "digests": digests,
        },
    }
    return {
        "case": case,
        "facts": facts,
        "output": output,
        "gate": gate,
        "markdown": markdown,
        "markdown_sha256": hashlib.sha256(markdown.encode("utf-8")).hexdigest(),
        "digests": digests,
        "record": record,
        "version": version,
        "status": status,
    }


def _store_result(
    result: dict[str, Any], store: Store, edits: list[Any] | None = None
) -> None:
    store.upsert(result["record"], result["markdown"], edits or [])


def run_statement(
    case: dict[str, Any],
    transport: HttpTransport | None = None,
    store: Store | None = None,
    config: ModelConfig | None = None,
) -> dict[str, Any]:
    validate_case(case)
    facts = _build_facts(case)
    if transport is None:
        config = config or ModelConfig.from_env()
        transport = HttpTransport(config)
    raw = transport.complete(build_messages(facts))
    output = parse_output(raw)
    gate = check_output(output, facts)
    store = store or Store()
    version = store.next_version(case["case_id"].strip(), canonical_digest(case))
    status = "model_validated" if gate["passed"] else "gate_failed"
    result = assemble(case, facts, output, gate, version, status)
    _store_result(result, store)
    result["http_requests"] = transport.requests
    if not gate["passed"]:
        raise GateFailure(gate, result["digests"]["review_id"])
    return result


def run_agent_card(
    case: dict[str, Any],
    decide: Any = None,
    transport: Any = None,
    store: Store | None = None,
    config: ModelConfig | None = None,
) -> dict[str, Any]:
    """Runtime model reads evidence through tools, then submits the final answer."""
    validate_case(case)
    facts = _build_facts(case)
    source_refs = [
        {"name": item["name"].strip(), "version": item["version"].strip()}
        for item in case["sources"]
    ]
    if decide is None:
        if transport is None:
            if config is None:
                config = ModelConfig.from_env()
            transport = HttpTransport(config)

        def default_decide(state: dict[str, Any], trace: list[dict[str, Any]]) -> dict[str, Any]:
            tools = json.dumps(state["tools"], ensure_ascii=False)
            history = json.dumps(trace, ensure_ascii=False, default=str)
            instruction = (
                "你可以调用只读工具读取薪酬样本与分位证据，然后一次性给出最终说明。"
                "每步只输出一个 JSON 对象：\n"
                '调用工具时：{"action":"tool","tool":"工具名","args":{...},"reason":"为什么查"}\n'
                '给出终稿时：{"action":"final","output":{六个键},"reason":"结论"}\n'
                f"可用工具：{tools}\n已执行步骤：{history}\n"
                f"当前是第 {state['step']} 步，最多 {TOOL_STEP_LIMIT} 步。"
                "至少先调用两个不同工具读取证据，再给终稿；终稿必须通过全部确定性门禁。"
            )
            return transport.complete(
                build_messages(facts) + [{"role": "user", "content": instruction}]
            )

        decide_fn = default_decide
    else:
        decide_fn = decide
    output, trace = _run_agent_plan(facts, source_refs, decide_fn)
    used = [item["tool"] for item in trace if item.get("action") == "tool" and item.get("ok")]
    if len(set(used)) < 2:
        raise PlanError("agent must read at least two distinct evidence tools before final")
    gate = check_output(output, facts)
    plan = plan_summary(trace)
    plan["trace"] = trace
    plan["explanation"] = explain_trace(trace)
    store = store or Store()
    version = store.next_version(case["case_id"].strip(), canonical_digest(case))
    result = assemble(case, facts, output, gate, version, "model_validated", plan)
    _store_result(result, store)
    result["http_requests"] = getattr(transport, "requests", 0)
    return result


def apply_edits(
    review_id: str, patch: dict[str, Any], store: Store | None = None
) -> dict[str, Any]:
    store = store or Store()
    stored = store.get(review_id)
    if stored is None:
        raise StatementNotFound(review_id)
    if stored["status"] == "confirmed":
        raise ConfirmedVersionError("confirmed version cannot be edited")
    if not isinstance(patch, dict) or not patch:
        raise EditsRejected("patch must be a non-empty object")
    unknown = sorted(set(patch) - set(OUTPUT_KEYS))
    if unknown:
        raise EditsRejected(f"unknown edit keys: {unknown}")
    output = copy.deepcopy(stored["payload"]["output"])
    output.update(patch)
    try:
        output = parse_output(output)
    except ModelOutputError as exc:
        raise EditsRejected(str(exc)) from exc
    case = stored["payload"]["case"]
    facts = stored["payload"]["facts"]
    gate = check_output(output, facts)
    version = store.next_version(stored["case_id"], stored["input_sha256"])
    result = assemble(case, facts, output, gate, version, "edited")
    stamp = {"at": result["record"]["updated_at"], "keys": sorted(patch)}
    edits = stored["edits"] + [stamp]
    _store_result(result, store, edits)
    result["edits"] = edits
    if not gate["passed"]:
        raise GateFailure(gate, result["digests"]["review_id"])
    return result


def confirm_statement(review_id: str, store: Store | None = None) -> dict[str, Any]:
    store = store or Store()
    stored = store.get(review_id)
    if stored is None:
        raise StatementNotFound(review_id)
    payload = stored["payload"]
    plan = payload.get("plan") or {}
    recomputed = digest_of(
        {
            "input": payload["digests"]["input_sha256"],
            "facts": payload["digests"]["facts_sha256"],
            "output": payload["output"],
            "gate": {
                "passed": payload["gate"]["passed"],
                "failed": payload["gate"]["failed"],
            },
            "plan": plan,
        }
    )
    if recomputed != payload["digests"]["final_sha256"]:
        raise TamperError("stored payload does not match its digest")
    if canonical_digest(payload["case"]) != payload["digests"]["input_sha256"]:
        raise TamperError("stored case does not match its input digest")
    fresh = _build_facts(payload["case"])
    if digest_of(fresh) != payload["digests"]["facts_sha256"]:
        raise TamperError("facts no longer reproduce the stored digest")
    if plan.get("trace"):
        source_refs = [
            {"name": item["name"].strip(), "version": item["version"].strip()}
            for item in payload["case"]["sources"]
        ]
        replay_tools(fresh, source_refs, plan["trace"])
    gate = check_output(payload["output"], fresh)
    if not gate["passed"]:
        raise TamperError("stored output no longer passes the deterministic gates")
    if stored["status"] == "confirmed":
        return stored
    record = dict(stored)
    record["status"] = "confirmed"
    store.upsert(record, stored["markdown"], stored["edits"])
    confirmed = store.get(review_id)
    assert confirmed is not None
    return confirmed
