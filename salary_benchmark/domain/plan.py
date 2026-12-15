"""Model-driven tool-or-final planning for salary-benchmark."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any

from salary_benchmark.domain.gate import check_output
from salary_benchmark.domain.tools import (
    TOOL_STEP_LIMIT,
    TOOL_VERSION,
    ToolError,
    ToolNotFoundError,
    ToolRegistry,
)

ActionCallback = Callable[[dict[str, Any], list[dict[str, Any]]], dict[str, Any]]


class PlanError(ValueError):
    """The plan violates the tool-or-final protocol."""


class PlanStepLimitError(PlanError):
    """The planner exceeded the allowed number of decisions."""


def _step_record(
    index: int,
    action: str,
    payload: dict[str, Any],
    *,
    ok: bool,
    observation: dict[str, Any] | None = None,
    error: str = "",
    observation_sha256: str = "",
) -> dict[str, Any]:
    return {
        "step": index,
        "action": action,
        "tool": payload.get("tool"),
        "args": payload.get("args", {}),
        "reason": payload.get("reason", ""),
        "ok": ok,
        "observation": observation,
        "observation_sha256": observation_sha256,
        "error": error,
        "output": payload.get("output"),
    }


def _decision(step: Any, index: int) -> dict[str, Any]:
    if not isinstance(step, dict):
        raise PlanError(f"step {index} must be an object")
    action = step.get("action")
    if action not in {"tool", "final"}:
        raise PlanError(f"step {index} action must be tool or final")
    if action == "tool":
        expected = {"action", "tool", "args", "reason"}
    else:
        expected = {"action", "output", "reason"}
    extra = [key for key in step if key not in expected]
    missing = [key for key in expected if key not in step]
    if missing or extra:
        raise PlanError(f"step {index} {action} keys must be exactly {sorted(expected)}")
    if not isinstance(step["reason"], str) or not step["reason"].strip():
        raise PlanError(f"step {index} reason must be a non-empty string")
    if action == "tool" and not isinstance(step["args"], dict):
        raise PlanError(f"step {index} args must be an object")
    return step


def validate_output(facts: dict[str, Any], output: Any) -> dict[str, Any]:
    if not isinstance(output, dict):
        raise PlanError("final output must be an object")
    report = check_output(output, facts)
    if not report["passed"]:
        raise PlanError("门禁未通过：" + "、".join(report["failed"]))
    return output


def run_agent_plan(
    facts: dict[str, Any],
    source_refs: list[dict[str, Any]],
    decide: ActionCallback,
    *,
    max_steps: int = TOOL_STEP_LIMIT,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    registry = ToolRegistry(facts, source_refs)
    trace: list[dict[str, Any]] = []
    feedback: list[str] = []
    tool_calls = 0
    last_error = ""
    for index in range(1, max_steps + 1):
        try:
            step = decide(
                {
                    "step": index,
                    "tools": registry.describe(),
                    "trace": trace,
                    "feedback": feedback[-3:],
                },
                trace,
            )
        except PlanStepLimitError:
            raise
        except Exception as exc:
            last_error = f"model decision failed at step {index}: {exc}"
            feedback.append(last_error)
            continue
        try:
            step = _decision(step, index)
        except PlanError as exc:
            last_error = str(exc)
            feedback.append(f"第 {index} 步决策不合法：{exc}")
            continue
        if step["action"] == "tool":
            try:
                result = registry.call(step["tool"], step["args"])
            except ToolNotFoundError as exc:
                trace.append(
                    _step_record(len(trace) + 1, "tool", step, ok=False, error=str(exc))
                )
                raise PlanError(str(exc)) from exc
            except ToolError as exc:
                error = f"{type(exc).__name__}: {exc}"
                trace.append(
                    _step_record(len(trace) + 1, "tool", step, ok=False, error=error)
                )
                feedback.append(f"工具 {step['tool']} 失败：{error}")
                continue
            tool_calls += 1
            trace.append(
                _step_record(
                    len(trace) + 1,
                    "tool",
                    step,
                    ok=True,
                    observation=result["observation"],
                    observation_sha256=result["observation_sha256"],
                )
            )
            continue
        if tool_calls == 0:
            last_error = "final before any successful tool call"
            feedback.append(last_error)
            continue
        try:
            checked = validate_output(facts, step["output"])
        except PlanError as exc:
            last_error = str(exc)
            feedback.append(f"终稿未通过门禁，必须修改后重交：{exc}")
            continue
        trace.append(_step_record(len(trace) + 1, "final", step, ok=True))
        return checked, trace
    detail = f"; last error: {last_error}" if last_error else ""
    raise PlanStepLimitError(f"plan exceeded {max_steps} steps without final{detail}")


def _digest(payload: Any) -> str:
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _exact_keys(value: Any, expected: set[str], label: str) -> None:
    if not isinstance(value, dict):
        raise PlanError(f"{label} must be an object")
    actual = set(value)
    if actual != expected:
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        raise PlanError(f"{label} keys mismatch; missing={missing} extra={extra}")


def _validate_trace_item(item: Any, index: int, last: bool) -> None:
    _exact_keys(
        item,
        {
            "step",
            "action",
            "tool",
            "args",
            "reason",
            "ok",
            "observation",
            "observation_sha256",
            "error",
            "output",
        },
        f"trace[{index - 1}]",
    )
    if item["step"] != index:
        raise PlanError(f"trace step must be consecutive at step {index}")
    if item["action"] not in {"tool", "final"}:
        raise PlanError(f"step {index} action must be tool or final")
    if not isinstance(item["reason"], str) or not item["reason"].strip():
        raise PlanError(f"step {index} reason must be a non-empty string")
    if not isinstance(item["args"], dict):
        raise PlanError(f"step {index} args must be an object")
    if not isinstance(item["ok"], bool):
        raise PlanError(f"step {index} ok must be boolean")
    if item["action"] == "final":
        if not last:
            raise PlanError(f"final must be the unique last step (step {index})")
        if item["ok"] is not True:
            raise PlanError(f"final step {index} must be successful")
        if item["tool"] is not None or item["args"]:
            raise PlanError(f"final step {index} must not carry tool arguments")
        if item["observation"] is not None or item["observation_sha256"]:
            raise PlanError(f"final step {index} must not carry an observation")
        if item["error"]:
            raise PlanError(f"final step {index} must not carry an error")
        if not isinstance(item.get("output"), dict):
            raise PlanError(f"final step {index} must carry an output object")
        return
    if last:
        raise PlanError("trace must end with a final step")
    if item["output"] is not None:
        raise PlanError(f"tool step {index} must not carry output")
    if not isinstance(item["tool"], str) or not item["tool"].strip():
        raise PlanError(f"step {index} tool must be non-empty")
    if item["ok"]:
        if not isinstance(item["observation"], dict):
            raise PlanError(f"step {index} successful tool needs an observation object")
        if not isinstance(item["observation_sha256"], str) or len(item["observation_sha256"]) != 64:
            raise PlanError(f"step {index} successful tool needs a sha256")
        if item["error"]:
            raise PlanError(f"step {index} successful tool must not carry an error")
    else:
        if item["observation"] is not None or item["observation_sha256"]:
            raise PlanError(f"step {index} failed tool must not carry an observation")
        if not isinstance(item["error"], str) or not item["error"].strip():
            raise PlanError(f"step {index} failed tool needs an error")


def validate_plan(
    facts: dict[str, Any],
    source_refs: list[dict[str, Any]],
    plan: dict[str, Any],
    model_output: dict[str, Any],
) -> None:
    """Validate the stored plan as a whole and replay every tool step.

    The check deliberately does not trust any derived summary in ``plan``:
    step numbers, tool order, success/failure bodies, the unique final step,
    explanation and final-output binding are all recomputed here.
    """
    _exact_keys(
        plan,
        {
            "tool_version",
            "step_limit",
            "step_count",
            "tool_calls",
            "tools",
            "trace",
            "explanation",
            "final_output_sha256",
        },
        "plan",
    )
    if plan["tool_version"] != TOOL_VERSION:
        raise PlanError("plan tool_version mismatch")
    if plan["step_limit"] != TOOL_STEP_LIMIT:
        raise PlanError("plan step_limit mismatch")
    trace = plan["trace"]
    if not isinstance(trace, list) or not trace:
        raise PlanError("plan trace must be a non-empty array")
    if plan["step_count"] != len(trace):
        raise PlanError("plan step_count mismatch")
    for index, item in enumerate(trace, start=1):
        _validate_trace_item(item, index, index == len(trace))
    final = trace[-1]
    if final["action"] != "final":
        raise PlanError("plan trace must end with final")
    if final["output"] != model_output:
        raise PlanError("final output does not equal the original model output")
    if plan["final_output_sha256"] != _digest(model_output):
        raise PlanError("plan final_output_sha256 mismatch")
    successful = [
        item["tool"] for item in trace if item["action"] == "tool" and item["ok"]
    ]
    if len(set(successful)) < 2:
        raise PlanError("agent must read at least two distinct evidence tools")
    expected = plan_summary(trace)
    for key in ("tool_version", "step_limit", "step_count", "tool_calls", "tools"):
        if plan[key] != expected[key]:
            raise PlanError(f"plan {key} mismatch")
    if plan["explanation"] != explain_trace(trace):
        raise PlanError("plan explanation mismatch")

    registry = ToolRegistry(facts, source_refs)
    for item in trace:
        if item["action"] != "tool":
            continue
        try:
            result = registry.call(item["tool"], item["args"])
        except Exception as exc:  # noqa: BLE001 - exact type/message is the contract
            if item["ok"]:
                raise PlanError(f"tool step {item['step']} now fails: {exc}") from exc
            actual = f"{type(exc).__name__}: {exc}"
            if actual != item["error"]:
                raise PlanError(f"failed tool replay mismatch at step {item['step']}") from exc
            continue
        if not item["ok"]:
            raise PlanError(f"tool step {item['step']} now succeeds but was stored as failed")
        if result["observation_sha256"] != item["observation_sha256"]:
            raise PlanError(f"tool observation digest mismatch at step {item['step']}")
        if result["observation"] != item["observation"]:
            raise PlanError(f"tool observation content mismatch at step {item['step']}")


def replay_tools(
    facts: dict[str, Any],
    source_refs: list[dict[str, Any]],
    trace: list[dict[str, Any]],
) -> None:
    """Recompute every successful observation and compare content and digest."""
    registry = ToolRegistry(facts, source_refs)
    for item in trace:
        if not isinstance(item, dict) or item.get("action") != "tool" or item.get("ok") is not True:
            continue
        result = registry.call(item.get("tool"), item.get("args"))
        if result["observation_sha256"] != item.get("observation_sha256"):
            raise PlanError(f"tool observation digest mismatch at step {item.get('step')}")
        if result["observation"] != item.get("observation"):
            raise PlanError(f"tool observation content mismatch at step {item.get('step')}")


def plan_summary(trace: list[dict[str, Any]]) -> dict[str, Any]:
    tools = [item["tool"] for item in trace if item.get("action") == "tool" and item.get("ok")]
    return {
        "tool_version": TOOL_VERSION,
        "step_limit": TOOL_STEP_LIMIT,
        "step_count": len(trace),
        "tool_calls": len(tools),
        "tools": tools,
    }


def explain_trace(trace: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for item in trace:
        if item.get("action") == "tool":
            status = "成功" if item.get("ok") else "失败"
            lines.append(
                f"第 {item['step']} 步：查 {item['tool']}（{status}）；"
                f"原因：{item.get('reason', '')}"
            )
        else:
            lines.append(f"第 {item['step']} 步：给出薪酬分位与对标样本结论")
    return "\n".join(lines)


def dump_trace(trace: list[dict[str, Any]]) -> str:
    return json.dumps(trace, ensure_ascii=False, sort_keys=True, separators=(",", ":"))