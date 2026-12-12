"""Read-only evidence tools for salary-benchmark."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any

from salary_benchmark.domain.spec import CALIBERS

TOOL_VERSION = "1.0"
TOOL_STEP_LIMIT = 5


class ToolError(ValueError):
    """Unknown tool, bad arguments or unavailable object."""


class ToolNotFoundError(ToolError):
    """The requested tool is not registered."""


class ToolArgumentError(ToolError):
    """Arguments do not match the tool contract."""


def _sha(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _require_str(args: dict[str, Any], key: str) -> str:
    if key not in args:
        raise ToolArgumentError(f"missing argument: {key}")
    value = args[key]
    if not isinstance(value, str) or not value.strip():
        raise ToolArgumentError(f"argument {key} must be a non-empty string")
    return value.strip()


def _only(args: dict[str, Any], keys: tuple[str, ...]) -> None:
    extra = [key for key in args if key not in keys]
    if extra:
        raise ToolArgumentError(f"unexpected arguments: {sorted(extra)}")


class ToolRegistry:
    """Deterministic read-only view over salary facts."""

    def __init__(self, facts: dict[str, Any], source_refs: list[dict[str, Any]]) -> None:
        self.facts = facts
        self.source_refs = source_refs
        self._samples = {row["sample_id"]: row for row in facts["samples"]}
        self._tools: dict[str, tuple[str, Callable[[dict[str, Any]], dict[str, Any]]]] = {
            "salary_overview": (
                "总览：目标岗位、城市系数表、样本/可用/剔除计数、推荐口径与问题码",
                self._salary_overview,
            ),
            "target_detail": (
                "读取目标岗位职责、年包口径、当前年包与折算差",
                self._target_detail,
            ),
            "caliber_detail": (
                "按 A/B/C 读取口径范围、样本量、P25/P50/P75 与是否充足",
                self._caliber_detail,
            ),
            "sample_detail": (
                "按样本编号读取城市、职级、年包、时效、权重与折算值",
                self._sample_detail,
            ),
            "stance_detail": (
                "读取目标年包相对推荐口径 P25/P50/P75 的定位与差额百分比",
                self._stance_detail,
            ),
            "problem_detail": (
                "按问题码读取严重度、依据、锚点与处置要求",
                self._problem_detail,
            ),
            "source_lookup": (
                "按 S 序号读取来源名称与版本",
                self._source_lookup,
            ),
        }

    def describe(self) -> list[dict[str, Any]]:
        return [
            {"name": name, "description": desc} for name, (desc, _) in sorted(self._tools.items())
        ]

    def call(self, name: Any, args: Any) -> dict[str, Any]:
        if not isinstance(name, str) or name not in self._tools:
            raise ToolNotFoundError(f"unknown tool: {name!r}")
        if not isinstance(args, dict):
            raise ToolArgumentError("arguments must be an object")
        _, handler = self._tools[name]
        observation = handler(args)
        return {
            "tool": name,
            "args": args,
            "observation": observation,
            "observation_sha256": _sha(observation),
        }

    def _salary_overview(self, args: dict[str, Any]) -> dict[str, Any]:
        _only(args, ())
        facts = self.facts
        return {
            "as_of": facts["as_of"],
            "target": {
                "position_id": facts["target"]["position_id"],
                "title": facts["target"]["title"],
                "job_family": facts["target"]["job_family"],
                "level": facts["target"]["level"],
                "city": facts["target"]["city"],
                "current_annual": facts["target"]["current_annual"],
                "computed_annual": facts["target"]["computed_annual"],
                "package_gap": facts["target"]["package_gap"],
            },
            "table": facts["table"],
            "counts": facts["counts"],
            "recommended": facts["recommended"],
            "stance": facts["stance"],
            "problem_codes": [row["code"] for row in facts["problems"]],
        }

    def _target_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        _only(args, ())
        return dict(self.facts["target"])

    def _caliber_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        code = _require_str(args, "code")
        _only(args, ("code",))
        allowed = tuple(row["code"] for row in CALIBERS)
        if code not in allowed:
            raise ToolArgumentError(f"code must be one of {allowed}")
        rows = [item for item in self.facts["calibers"] if item["code"] == code]
        if not rows:
            raise ToolArgumentError(f"unknown caliber: {code}")
        return dict(rows[0])

    def _sample_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        sample_id = _require_str(args, "sample_id")
        _only(args, ("sample_id",))
        row = self._samples.get(sample_id)
        if row is None:
            raise ToolArgumentError(f"unknown sample_id: {sample_id}")
        return dict(row)

    def _stance_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        _only(args, ())
        return dict(self.facts["stance"])

    def _problem_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        code = _require_str(args, "code")
        _only(args, ("code",))
        rows = [item for item in self.facts["problems"] if item["code"] == code]
        if not rows:
            raise ToolArgumentError(f"unknown problem code: {code}")
        return {"code": code, "count": len(rows), "items": rows}

    def _source_lookup(self, args: dict[str, Any]) -> dict[str, Any]:
        source_id = _require_str(args, "source_id")
        _only(args, ("source_id",))
        if not source_id.startswith("S") or not source_id[1:].isdigit():
            raise ToolArgumentError("source_id must look like S1")
        position = int(source_id[1:]) - 1
        if position < 0 or position >= len(self.source_refs):
            raise ToolArgumentError(f"unknown source: {source_id}")
        return {"source_id": source_id, **self.source_refs[position]}
