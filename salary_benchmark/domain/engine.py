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
    validate_plan,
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


def _model_meta(config: ModelConfig | None) -> dict[str, Any]:
    if config is None:
        return {}
    return {
        "base_url": config.base_url,
        "model": config.model,
        "timeout_seconds": config.timeout_seconds,
        "api_key_present": bool(config.api_key),
    }


def _resolve_config() -> ModelConfig:
    from salary_benchmark.domain.ai_settings import effective_config

    return effective_config()


def _final_payload(
    case: dict[str, Any],
    facts: dict[str, Any],
    output: dict[str, Any],
    original_output: dict[str, Any],
    model_output: dict[str, Any],
    gate: dict[str, Any],
    plan: dict[str, Any],
    stage: str,
    edit_log: list[dict[str, Any]],
    model_meta: dict[str, Any],
) -> dict[str, Any]:
    return {
        "input": canonical_digest(case),
        "facts": digest_of(facts),
        "output": output,
        "original_output": original_output,
        "model_output": model_output,
        "gate": gate,
        "plan": plan,
        "stage": stage,
        "edit_log": edit_log,
        "model_meta": model_meta,
    }


def assemble(
    case: dict[str, Any],
    facts: dict[str, Any],
    output: dict[str, Any],
    gate: dict[str, Any],
    version: int,
    status: str,
    plan: dict[str, Any] | None = None,
    *,
    original_output: dict[str, Any] | None = None,
    model_output: dict[str, Any] | None = None,
    edit_log: list[dict[str, Any]] | None = None,
    model_meta: dict[str, Any] | None = None,
    stage: str | None = None,
) -> dict[str, Any]:
    original = copy.deepcopy(original_output if original_output is not None else output)
    model = copy.deepcopy(model_output if model_output is not None else original)
    plan_body = copy.deepcopy(plan) if plan else {}
    stage_name = stage or ("agent" if plan_body else "base")
    log = copy.deepcopy(edit_log or [])
    meta = copy.deepcopy(model_meta or {})
    final_sha = digest_of(
        _final_payload(
            case, facts, output, original, model, gate, plan_body, stage_name, log, meta
        )
    )
    digests = {
        "input_sha256": canonical_digest(case),
        "facts_sha256": digest_of(facts),
        "original_output_sha256": digest_of(original),
        "model_output_sha256": digest_of(model),
        "final_sha256": final_sha,
        "review_id": "SB-" + final_sha[:12].upper(),
        "markdown_sha256": "",
    }
    if plan_body:
        digests["plan_sha256"] = digest_of(plan_body)
    draft = build_draft(case)
    markdown = render_sheet(case, facts, output, gate, digests)
    markdown_sha = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
    digests["markdown_sha256"] = markdown_sha
    record = {
        "review_id": digests["review_id"],
        "case_id": case["case_id"].strip(),
        "input_sha256": digests["input_sha256"],
        "version": version,
        "status": status,
        "sample_count": facts["counts"]["recommended_n"],
        "p50": float(facts["recommended"]["p50"]) if facts["recommended"] else 0.0,
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "payload": {
            "case": copy.deepcopy(case),
            "draft": draft,
            "facts": copy.deepcopy(facts),
            "output": copy.deepcopy(output),
            "original_output": original,
            "model_output": model,
            "gate": copy.deepcopy(gate),
            "plan": plan_body,
            "digests": digests,
            "stage": stage_name,
            "edited": output != model,
            "edit_log": log,
            "model_meta": meta,
        },
    }
    return {
        "case": case,
        "facts": facts,
        "output": output,
        "original_output": original,
        "model_output": model,
        "gate": gate,
        "markdown": markdown,
        "markdown_sha256": markdown_sha,
        "digests": digests,
        "record": record,
        "version": version,
        "status": status,
        "stage": stage_name,
        "edited": output != model,
        "edit_log": log,
    }


def _store_result(result: dict[str, Any], store: Store, edits: list[Any] | None = None) -> None:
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
        config = config or _resolve_config()
        transport = HttpTransport(config)
    model_config = config or getattr(transport, "config", None)
    raw = transport.complete(build_messages(facts))
    output = parse_output(raw)
    gate = check_output(output, facts)
    store = store or Store()
    version = store.next_version(case["case_id"].strip(), canonical_digest(case))
    status = "model_validated" if gate["passed"] else "gate_failed"
    result = assemble(
        case,
        facts,
        output,
        gate,
        version,
        status,
        original_output=output,
        model_output=output,
        model_meta=_model_meta(model_config),
    )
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
    """Runtime model reads evidence through tools, then submits the final card."""
    validate_case(case)
    facts = _build_facts(case)
    source_refs = [
        {"name": item["name"].strip(), "version": item["version"].strip()}
        for item in case["sources"]
    ]
    if decide is None:
        if transport is None:
            if config is None:
                config = _resolve_config()
            transport = HttpTransport(config)

        def default_decide(state: dict[str, Any], trace: list[dict[str, Any]]) -> dict[str, Any]:
            tools = json.dumps(state["tools"], ensure_ascii=False)
            history = json.dumps(trace, ensure_ascii=False, default=str)
            feedback = json.dumps(state.get("feedback", []), ensure_ascii=False)
            instruction = (
                "你可以调用只读工具读取薪酬样本与分位证据，然后一次性给出"
                "薪酬分位对照说明。每步只输出 JSON：\n"
                '调用工具：{"action":"tool","tool":"工具名","args":{...},"reason":"为什么查"}\n'
                '给出终稿：{"action":"final","output":{六个键},"reason":"结论"}\n'
                f"可用工具：{tools}\n已执行步骤：{history}\n"
                f"最近失败反馈：{feedback}\n"
                "工具参数必须严格符合每个工具的 args_schema；problem_detail 和 "
                "caliber_detail 一次只传一个字符串 code，不要传数组。\n"
                f"第 {state['step']} 步，最多 {TOOL_STEP_LIMIT} 步。"
                "至少调用两个不同工具，再给终稿；终稿 sample_rows 必须覆盖 "
                "recommended.sample_ids 的全部样本；终稿必须通过全部确定性门禁。"
                "如果上次终稿被门禁拒绝，请按失败反馈修正后重交完整 JSON。"
            )
            return transport.complete(
                build_messages(facts) + [{"role": "user", "content": instruction}],
                allow_trailing=True,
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
    plan["final_output_sha256"] = digest_of(output)
    model_config = config or getattr(transport, "config", None)
    store = store or Store()
    version = store.next_version(case["case_id"].strip(), canonical_digest(case))
    result = assemble(
        case,
        facts,
        output,
        gate,
        version,
        "model_validated",
        plan,
        original_output=output,
        model_output=output,
        model_meta=_model_meta(model_config),
    )
    _store_result(result, store)
    result["http_requests"] = getattr(transport, "requests", 0)
    return result


def _result_from_stored(stored: dict[str, Any]) -> dict[str, Any]:
    payload = stored["payload"]
    return {
        "case": payload["case"],
        "facts": payload["facts"],
        "output": payload["output"],
        "original_output": payload["original_output"],
        "model_output": payload["model_output"],
        "gate": payload["gate"],
        "markdown": stored["markdown"],
        "markdown_sha256": payload["digests"].get("markdown_sha256", ""),
        "digests": payload["digests"],
        "record": stored,
        "version": stored["version"],
        "status": stored["status"],
        "stage": payload.get("stage", "base"),
        "edited": payload.get("edited", False),
        "edit_log": payload.get("edit_log", []),
        "edits": stored["edits"],
    }


def apply_edits(
    review_id: str, patch: dict[str, Any], store: Store | None = None
) -> dict[str, Any]:
    store = store or Store()
    stored = store.get(review_id)
    if stored is None:
        raise StatementNotFound(review_id)
    if stored["status"] == "confirmed":
        raise ConfirmedVersionError("confirmed version cannot be edited")
    _validate_stored(stored)
    if not isinstance(patch, dict) or not patch:
        raise EditsRejected("patch must be a non-empty object")
    unknown = sorted(set(patch) - set(OUTPUT_KEYS))
    if unknown:
        raise EditsRejected(f"unknown edit keys: {unknown}")
    payload = stored["payload"]
    current = copy.deepcopy(payload["output"])
    merged = copy.deepcopy(current)
    merged.update(copy.deepcopy(patch))
    try:
        edited_output = parse_output(merged)
    except ModelOutputError as exc:
        raise EditsRejected(str(exc)) from exc
    gate = check_output(edited_output, payload["facts"])
    if not gate["passed"]:
        raise GateFailure(gate)
    fields = sorted(patch)
    if edited_output == current:
        result = _result_from_stored(stored)
        result["edits"] = stored["edits"]
        return result
    version = store.next_version(stored["case_id"], stored["input_sha256"])
    entry = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "fields": fields,
        "before": {field: copy.deepcopy(current[field]) for field in fields},
        "after": {field: copy.deepcopy(edited_output[field]) for field in fields},
        "before_sha256": digest_of(current),
        "after_sha256": digest_of(edited_output),
    }
    edits = copy.deepcopy(stored["edits"])
    edits.append(entry)
    result = assemble(
        payload["case"],
        payload["facts"],
        edited_output,
        gate,
        version,
        "edited",
        payload.get("plan") or None,
        original_output=payload.get("original_output"),
        model_output=payload.get("model_output"),
        edit_log=edits,
        model_meta=payload.get("model_meta") or {},
        stage=payload.get("stage"),
    )
    _store_result(result, store, edits)
    result["edits"] = edits
    return result


def _validate_edit_log(
    model_output: dict[str, Any],
    output: dict[str, Any],
    edit_log: Any,
    facts: dict[str, Any],
) -> None:
    if not isinstance(edit_log, list):
        raise TamperError("edit log must be an array")
    current = copy.deepcopy(model_output)
    for index, entry in enumerate(edit_log, start=1):
        if not isinstance(entry, dict):
            raise TamperError(f"edit log entry {index} must be an object")
        stamp = entry.get("at")
        if not isinstance(stamp, str) or not stamp:
            raise TamperError(f"edit log entry {index} has no timestamp")
        try:
            datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        except ValueError as exc:
            raise TamperError(f"edit log entry {index} has an invalid timestamp") from exc
        fields = entry.get("fields")
        if (
            not isinstance(fields, list)
            or not fields
            or any(not isinstance(field, str) or field not in OUTPUT_KEYS for field in fields)
            or len(set(fields)) != len(fields)
            or fields != sorted(fields)
        ):
            raise TamperError(f"edit log entry {index} has invalid fields")
        before = entry.get("before")
        after = entry.get("after")
        if not isinstance(before, dict) or set(before) != set(fields):
            raise TamperError(f"edit log entry {index} before keys mismatch")
        if not isinstance(after, dict) or set(after) != set(fields):
            raise TamperError(f"edit log entry {index} after keys mismatch")
        if entry.get("before_sha256") != digest_of(current):
            raise TamperError(f"edit log entry {index} before digest mismatch")
        for field in fields:
            if current.get(field) != before[field]:
                raise TamperError(f"edit log entry {index} before value mismatch for {field}")
        candidate = copy.deepcopy(current)
        candidate.update(copy.deepcopy(after))
        try:
            candidate = parse_output(candidate)
        except ModelOutputError as exc:
            raise TamperError(f"edit log entry {index} produces invalid output") from exc
        gate = check_output(candidate, facts)
        if not gate["passed"]:
            raise TamperError(f"edit log entry {index} fails the deterministic gates")
        if entry.get("after_sha256") != digest_of(candidate):
            raise TamperError(f"edit log entry {index} after digest mismatch")
        for field in fields:
            if candidate[field] != after[field]:
                raise TamperError(f"edit log entry {index} after value mismatch for {field}")
        current = candidate
    if current != output:
        raise TamperError("edit log does not reproduce the stored output")
    if bool(edit_log) != (output != model_output):
        raise TamperError("edited flag does not match the edit log")


def _validate_stored(stored: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    payload = stored.get("payload")
    if not isinstance(payload, dict):
        raise TamperError("stored payload must be an object")
    case = payload.get("case")
    if not isinstance(case, dict):
        raise TamperError("stored case must be an object")
    try:
        validate_case(case)
    except CaseValidationError as exc:
        raise TamperError("stored case is invalid") from exc
    input_sha = canonical_digest(case)
    if stored.get("case_id") != case["case_id"].strip():
        raise TamperError("record case_id does not match the case")
    if stored.get("input_sha256") != input_sha:
        raise TamperError("record input digest does not match the case")
    if not isinstance(stored.get("version"), int) or stored["version"] < 1:
        raise TamperError("record version must be a positive integer")
    digests = payload.get("digests")
    if not isinstance(digests, dict):
        raise TamperError("stored digests must be an object")
    if digests.get("input_sha256") != input_sha:
        raise TamperError("payload input digest does not match the case")
    draft = build_draft(case)
    if payload.get("draft") != draft:
        raise TamperError("stored draft no longer reproduces from the case")
    try:
        fresh = build_facts(case)
    except FactsError as exc:
        raise TamperError("stored facts cannot be rebuilt") from exc
    if payload.get("facts") != fresh:
        raise TamperError("stored facts body no longer matches rebuilt facts")
    if digest_of(fresh) != digests.get("facts_sha256"):
        raise TamperError("facts digest does not match rebuilt facts")
    if digest_of(payload.get("facts")) != digests.get("facts_sha256"):
        raise TamperError("stored facts body does not match its digest")
    if stored.get("sample_count") != fresh["counts"]["recommended_n"]:
        raise TamperError("record sample count does not match rebuilt facts")
    expected_p50 = float(fresh["recommended"]["p50"]) if fresh["recommended"] else 0.0
    if stored.get("p50") != expected_p50:
        raise TamperError("record p50 does not match rebuilt facts")
    output = payload.get("output")
    try:
        parse_output(output)
    except ModelOutputError as exc:
        raise TamperError("stored output is not a valid output object") from exc
    gate = check_output(output, fresh)
    if payload.get("gate") != gate:
        raise TamperError("stored gate report does not match the rebuilt gate")
    if not gate["passed"]:
        raise TamperError("stored output no longer passes the deterministic gates")
    model_output = payload.get("model_output")
    original_output = payload.get("original_output", model_output)
    if not isinstance(model_output, dict) or not isinstance(original_output, dict):
        raise TamperError("stored original/model output must be objects")
    try:
        parse_output(model_output)
        parse_output(original_output)
    except ModelOutputError as exc:
        raise TamperError("stored original/model output is invalid") from exc
    if model_output != original_output:
        raise TamperError("stored model output does not equal the original output")
    if digest_of(model_output) != digests.get("model_output_sha256"):
        raise TamperError("model output digest mismatch")
    if digest_of(original_output) != digests.get("original_output_sha256"):
        raise TamperError("original output digest mismatch")
    plan = payload.get("plan") or {}
    if not isinstance(plan, dict):
        raise TamperError("stored plan must be an object")
    stage = payload.get("stage") or ("agent" if plan.get("trace") else "base")
    source_refs = [
        {"name": item["name"].strip(), "version": item["version"].strip()}
        for item in case["sources"]
    ]
    if stage == "agent":
        try:
            validate_plan(fresh, source_refs, plan, model_output)
        except PlanError as exc:
            raise TamperError(str(exc)) from exc
        if digests.get("plan_sha256") != digest_of(plan):
            raise TamperError("plan digest mismatch")
    elif stage == "base":
        if plan:
            raise TamperError("base stage must not carry an agent plan")
        if "plan_sha256" in digests:
            raise TamperError("base stage must not carry a plan digest")
    else:
        raise TamperError("unknown stored stage")
    edit_log = payload.get("edit_log", stored.get("edits", []))
    if edit_log != stored.get("edits"):
        raise TamperError("edit log and record edits differ")
    if payload.get("edited") != (output != model_output):
        raise TamperError("edited flag does not match the stored output")
    _validate_edit_log(model_output, output, edit_log, fresh)
    model_meta = payload.get("model_meta", {})
    if not isinstance(model_meta, dict):
        raise TamperError("model metadata must be an object")
    expected_final = digest_of(
        _final_payload(
            case,
            fresh,
            output,
            original_output,
            model_output,
            gate,
            plan,
            stage,
            edit_log,
            model_meta,
        )
    )
    if expected_final != digests.get("final_sha256"):
        raise TamperError("stored payload does not match its final digest")
    if stored.get("review_id") != "SB-" + expected_final[:12].upper():
        raise TamperError("stored review id does not match the final digest")
    rendered = render_sheet(case, fresh, output, gate, digests)
    if rendered != stored.get("markdown"):
        raise TamperError("stored markdown does not reproduce from the current objects")
    if hashlib.sha256(rendered.encode("utf-8")).hexdigest() != digests.get("markdown_sha256"):
        raise TamperError("stored markdown digest mismatch")
    return fresh, gate


def confirm_statement(review_id: str, store: Store | None = None) -> dict[str, Any]:
    store = store or Store()
    stored = store.get(review_id)
    if stored is None:
        raise StatementNotFound(review_id)
    _validate_stored(stored)
    if stored["status"] == "confirmed":
        return stored
    record = copy.deepcopy(stored)
    record["status"] = "confirmed"
    store.upsert(record, stored["markdown"], stored["edits"])
    confirmed = store.get(review_id)
    assert confirmed is not None
    return confirmed