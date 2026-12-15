"""Agent tool-or-final, replay, BYOK and multi-page UI tests."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from salary_benchmark.domain.ai_settings import (
    apply_env,
    save_settings,
    seal,
    settings_view,
    unseal,
)
from salary_benchmark.domain.engine import TamperError, confirm_statement, run_agent_card
from salary_benchmark.domain.model import HttpTransport, ModelConfig
from salary_benchmark.domain.plan import PlanError
from salary_benchmark.domain.plan import run_agent_plan as plan_steps
from salary_benchmark.domain.store import Store
from salary_benchmark.domain.tools import ToolArgumentError, ToolRegistry
from salary_benchmark.iface.web import app
from tests.conftest import sample_case


def _config(base: str) -> ModelConfig:
    return ModelConfig(base_url=base, model="synthetic", api_key="synthetic-key")


def _case():
    return sample_case()


def _refs(case):
    return [
        {"name": item["name"].strip(), "version": item["version"].strip()}
        for item in case["sources"]
    ]


def test_tools_are_disjoint_and_reject_unknown():
    from salary_benchmark.domain.facts import build_facts

    case = _case()
    reg = ToolRegistry(build_facts(case), _refs(case))
    tools = reg.describe()
    assert len(tools) == 7
    assert all(item["args_schema"]["type"] == "object" for item in tools)
    problem = next(item for item in tools if item["name"] == "problem_detail")
    assert problem["args_schema"]["properties"]["code"]["type"] == "string"
    with pytest.raises(ToolArgumentError):
        reg.call("sample_detail", {"sample_id": "S-99"})
    with pytest.raises(ToolArgumentError, match="one string code"):
        reg.call("problem_detail", {"code": ["R-SMALL", "R-BELOW"]})
    with pytest.raises(ToolArgumentError):
        reg.call("source_lookup", {"source_id": "S9"})
    with pytest.raises(ToolArgumentError):
        reg.call("salary_overview", {"extra": 1})


def test_unknown_tool_aborts_plan():
    case = _case()
    from salary_benchmark.domain.facts import build_facts

    def decide(state, trace):
        return {"action": "tool", "tool": "drop_table", "args": {}, "reason": "probe"}

    with pytest.raises(PlanError):
        plan_steps(build_facts(case), _refs(case), decide)


def test_final_before_any_tool_aborts_plan():
    from salary_benchmark.domain.facts import build_facts
    from tests.fixture_model import valid_output

    case = _case()
    facts = build_facts(case)
    output = valid_output(facts)

    def decide(state, trace):
        return {"action": "final", "output": output, "reason": "直接给答案"}

    with pytest.raises(PlanError):
        plan_steps(facts, _refs(case), decide)


def test_agent_requires_two_distinct_tools():
    from salary_benchmark.domain.facts import build_facts
    from tests.fixture_model import valid_output

    case = _case()
    facts = build_facts(case)
    output = valid_output(facts)
    calls = {"n": 0}

    def decide(state, trace):
        calls["n"] += 1
        if calls["n"] <= 2:
            return {"action": "tool", "tool": "salary_overview", "args": {}, "reason": "总览"}
        return {"action": "final", "output": output, "reason": "结论"}

    with pytest.raises(PlanError):
        run_agent_card(case, decide=decide, store=Store(":memory:"))


def test_agent_http_happy_path_and_plan_digest(model_state, model_server, tmp_path):
    from salary_benchmark.domain.facts import build_facts
    from tests.fixture_model import valid_output

    case = _case()
    output = valid_output(build_facts(case))
    model_state.enqueue(
        {"action": "tool", "tool": "salary_overview", "args": {}, "reason": "先看总览"}
    )
    model_state.enqueue(
        {"action": "tool", "tool": "caliber_detail", "args": {"code": "B"}, "reason": "看口径"}
    )
    model_state.enqueue({"action": "final", "output": output, "reason": "组织结论"})
    db = tmp_path / "agent.sqlite3"
    result = run_agent_card(case, transport=HttpTransport(_config(model_server)), store=Store(db))
    plan = result["record"]["payload"]["plan"]
    assert plan["tool_calls"] == 2
    assert plan["step_count"] == 3
    assert plan["tools"] == ["salary_overview", "caliber_detail"]
    assert result["digests"]["plan_sha256"]
    assert result["http_requests"] == 3
    confirmed = confirm_statement(result["digests"]["review_id"], store=Store(db))
    assert confirmed["status"] == "confirmed"


def test_agent_retries_rejected_final_and_keeps_trace_consecutive(tmp_path):
    from salary_benchmark.domain.facts import build_facts
    from tests.fixture_model import valid_output

    case = _case()
    facts = build_facts(case)
    output = valid_output(facts)
    calls = {"n": 0}

    def decide(state, trace):
        calls["n"] += 1
        if calls["n"] == 1:
            return {"action": "tool", "tool": "salary_overview", "args": {}, "reason": "总览"}
        if calls["n"] == 2:
            return {
                "action": "tool",
                "tool": "caliber_detail",
                "args": {"code": "B"},
                "reason": "看口径",
            }
        if calls["n"] == 3:
            return {
                "action": "final",
                "output": {**output, "sample_rows": []},
                "reason": "故意漏样本，触发 G2-2",
            }
        return {"action": "final", "output": output, "reason": "按反馈修正"}

    result = run_agent_card(case, decide=decide, store=Store(tmp_path / "retry.sqlite3"))
    plan = result["record"]["payload"]["plan"]
    assert plan["step_count"] == 3
    assert [item["step"] for item in plan["trace"]] == [1, 2, 3]
    assert result["gate"]["passed"] is True


def test_confirm_replays_tools_and_rejects_tamper(model_state, model_server, tmp_path):
    from salary_benchmark.domain.facts import build_facts
    from tests.fixture_model import valid_output

    case = _case()
    output = valid_output(build_facts(case))
    model_state.enqueue(
        {"action": "tool", "tool": "stance_detail", "args": {}, "reason": "看定位"}
    )
    model_state.enqueue(
        {
            "action": "tool",
            "tool": "sample_detail",
            "args": {"sample_id": "S-01"},
            "reason": "看样本",
        }
    )
    model_state.enqueue({"action": "final", "output": output, "reason": "成稿"})
    db = tmp_path / "tamper.sqlite3"
    result = run_agent_card(case, transport=HttpTransport(_config(model_server)), store=Store(db))
    record = Store(db).get(result["digests"]["review_id"])
    assert record is not None
    record["payload"]["plan"]["trace"][0]["observation_sha256"] = "0" * 64
    Store(db).upsert(record, record["markdown"], record["edits"])
    with pytest.raises(TamperError):
        confirm_statement(result["digests"]["review_id"], store=Store(db))


def test_byok_seal_save_and_apply_env(tmp_path, monkeypatch):
    monkeypatch.setenv("SALARY_BENCHMARK_DB", str(tmp_path / "settings.sqlite3"))
    monkeypatch.setenv("SALARY_BENCHMARK_SETTINGS_SECRET", "unit-test-secret")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    token = seal("sk-unit-12345678")
    assert unseal(token) == "sk-unit-12345678"
    view = save_settings("https://api.example.com/v1", "glm-4.6", "sk-unit-12345678")
    assert view["key_masked"].endswith("5678")
    assert "sk-unit" not in view["key_masked"]
    stored = settings_view()
    assert "sk-unit" not in json.dumps(stored, ensure_ascii=False)
    apply_env()
    import os

    assert "LLM_API_KEY" not in os.environ


def test_seven_pages_and_static(tmp_path, monkeypatch):
    monkeypatch.setenv("SALARY_BENCHMARK_DB", str(tmp_path / "web.sqlite3"))
    client = TestClient(app)
    for path in ("/", "/workbench", "/method", "/assistant", "/settings", "/about"):
        response = client.get(path)
        assert response.status_code == 200, path
    assert client.get("/static/app.css").status_code == 200
    assert client.get("/healthz").json()["status"] == "ok"


def test_agent_endpoint_maps_model_errors(tmp_path, monkeypatch):
    monkeypatch.setenv("SALARY_BENCHMARK_DB", str(tmp_path / "web2.sqlite3"))
    client = TestClient(app)
    response = client.post("/agent/reports", json=_case())
    assert response.status_code in (409, 503)
    assert "detail" in response.json()


def test_detail_and_confirm_routes(model_state, model_server, tmp_path, monkeypatch):
    from salary_benchmark.domain.facts import build_facts
    from tests.fixture_model import valid_output

    monkeypatch.setenv("SALARY_BENCHMARK_DB", str(tmp_path / "web3.sqlite3"))
    case = _case()
    output = valid_output(build_facts(case))
    model_state.enqueue({"action": "tool", "tool": "target_detail", "args": {}, "reason": "看目标"})
    model_state.enqueue({"action": "tool", "tool": "stance_detail", "args": {}, "reason": "看定位"})
    model_state.enqueue({"action": "final", "output": output, "reason": "成稿"})
    result = run_agent_card(case, transport=HttpTransport(_config(model_server)), store=Store())
    client = TestClient(app)
    detail = client.get(f"/reports/{result['digests']['review_id']}/page")
    assert detail.status_code == 200
    assert "对标样本与可比性" in detail.text
    confirmed = client.post(
        f"/reports/{result['digests']['review_id']}/confirm-page", follow_redirects=False
    )
    assert confirmed.status_code == 303
