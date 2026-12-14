"""Regression tests for the SB-R1/SB-R2 hardening contract."""

from __future__ import annotations

import copy
import json

import pytest

from salary_benchmark.domain.ai_settings import (
    apply_env,
    clear_key,
    effective_config,
    save_settings,
    settings_view,
)
from salary_benchmark.domain.engine import (
    ConfirmedVersionError,
    TamperError,
    apply_edits,
    confirm_statement,
    run_agent_card,
    run_statement,
)
from salary_benchmark.domain.facts import build_facts
from salary_benchmark.domain.model import HttpTransport, ModelConfig
from salary_benchmark.domain.store import Store
from tests.conftest import sample_case
from tests.fixture_model import valid_output


def _config(base: str) -> ModelConfig:
    return ModelConfig(base_url=base, model="synthetic", api_key="synthetic-key", timeout_seconds=5)


def _base(tmp_path, model_server, model_state):
    case = sample_case()
    facts = build_facts(case)
    model_state.payload = valid_output(facts)
    return run_statement(
        case,
        transport=HttpTransport(_config(model_server)),
        store=Store(tmp_path / "base.sqlite3"),
    )


def _agent(tmp_path, model_server, model_state):
    case = sample_case()
    facts = build_facts(case)
    output = valid_output(facts)
    model_state.enqueue(
        {"action": "tool", "tool": "salary_overview", "args": {}, "reason": "总览"}
    )
    model_state.enqueue(
        {"action": "tool", "tool": "caliber_detail", "args": {"code": "B"}, "reason": "看口径"}
    )
    model_state.enqueue({"action": "final", "output": output, "reason": "成稿"})
    return run_agent_card(
        case,
        transport=HttpTransport(_config(model_server)),
        store=Store(tmp_path / "agent.sqlite3"),
    )


def _replace(record, db):
    Store(db).upsert(record, record["markdown"], record["edits"])


def _edit_summary(result):
    return result["output"]["summary"] + " 复核时保持同一口径。"


def test_confirm_rejects_stored_markdown_tamper(model_server, model_state, tmp_path):
    result = _base(tmp_path, model_server, model_state)
    db = tmp_path / "base.sqlite3"
    record = Store(db).get(result["digests"]["review_id"])
    record["markdown"] += "\n被篡改\n"
    _replace(record, db)
    with pytest.raises(TamperError, match="markdown"):
        confirm_statement(result["digests"]["review_id"], store=Store(db))


def test_confirm_rejects_facts_body_with_old_digest(model_server, model_state, tmp_path):
    result = _base(tmp_path, model_server, model_state)
    db = tmp_path / "base.sqlite3"
    record = Store(db).get(result["digests"]["review_id"])
    record["payload"]["facts"]["counts"]["recommended_n"] += 1
    _replace(record, db)
    with pytest.raises(TamperError, match="facts"):
        confirm_statement(result["digests"]["review_id"], store=Store(db))


def test_confirm_rejects_agent_trace_tamper(model_server, model_state, tmp_path):
    result = _agent(tmp_path, model_server, model_state)
    db = tmp_path / "agent.sqlite3"
    record = Store(db).get(result["digests"]["review_id"])
    record["payload"]["plan"]["trace"][0]["observation_sha256"] = "0" * 64
    _replace(record, db)
    with pytest.raises(TamperError):
        confirm_statement(result["digests"]["review_id"], store=Store(db))


def test_confirm_rejects_missing_plan(model_server, model_state, tmp_path):
    result = _agent(tmp_path, model_server, model_state)
    db = tmp_path / "agent.sqlite3"
    record = Store(db).get(result["digests"]["review_id"])
    record["payload"]["plan"] = {}
    record["payload"]["digests"].pop("plan_sha256", None)
    _replace(record, db)
    with pytest.raises(TamperError, match="plan"):
        confirm_statement(result["digests"]["review_id"], store=Store(db))


def test_confirm_rejects_invalid_final_output(model_server, model_state, tmp_path):
    result = _agent(tmp_path, model_server, model_state)
    db = tmp_path / "agent.sqlite3"
    record = Store(db).get(result["digests"]["review_id"])
    record["payload"]["plan"]["trace"][-1]["output"]["summary"] = "被改"
    _replace(record, db)
    with pytest.raises(TamperError, match="final output"):
        confirm_statement(result["digests"]["review_id"], store=Store(db))


def test_confirmed_version_cannot_be_edited(model_server, model_state, tmp_path):
    result = _agent(tmp_path, model_server, model_state)
    db = tmp_path / "agent.sqlite3"
    confirm_statement(result["digests"]["review_id"], store=Store(db))
    with pytest.raises(ConfirmedVersionError):
        apply_edits(
            result["digests"]["review_id"],
            {"summary": _edit_summary(result)},
            store=Store(db),
        )


def test_confirm_rejects_edit_log_value_tamper(model_server, model_state, tmp_path):
    result = _agent(tmp_path, model_server, model_state)
    db = tmp_path / "agent.sqlite3"
    edited = apply_edits(
        result["digests"]["review_id"],
        {"summary": _edit_summary(result)},
        store=Store(db),
    )
    record = Store(db).get(edited["digests"]["review_id"])
    record["payload"]["edit_log"][0]["before"]["summary"] = "被改"
    _replace(record, db)
    with pytest.raises(TamperError, match="edit log"):
        confirm_statement(edited["digests"]["review_id"], store=Store(db))


def test_legal_edit_preserves_plan_original_and_log(model_server, model_state, tmp_path):
    result = _agent(tmp_path, model_server, model_state)
    db = tmp_path / "agent.sqlite3"
    before = copy.deepcopy(result["output"])
    edited = apply_edits(
        result["digests"]["review_id"],
        {"summary": _edit_summary(result)},
        store=Store(db),
    )
    payload = edited["record"]["payload"]
    assert payload["stage"] == "agent"
    assert payload["plan"] == result["record"]["payload"]["plan"]
    assert payload["original_output"] == before
    assert payload["model_output"] == before
    assert payload["edited"] is True
    assert edited["edits"][0]["fields"] == ["summary"]
    assert edited["edits"][0]["before"]["summary"] != edited["edits"][0]["after"]["summary"]
    confirmed = confirm_statement(edited["digests"]["review_id"], store=Store(db))
    assert confirmed["status"] == "confirmed"
    assert "原模型稿摘要" in confirmed["markdown"]


def test_no_change_edit_keeps_same_version(model_server, model_state, tmp_path):
    result = _agent(tmp_path, model_server, model_state)
    db = tmp_path / "agent.sqlite3"
    same = apply_edits(
        result["digests"]["review_id"],
        {"summary": result["output"]["summary"]},
        store=Store(db),
    )
    assert same["digests"]["review_id"] == result["digests"]["review_id"]
    assert same["version"] == result["version"]
    assert same["edits"] == []


def test_base_stage_has_no_plan(model_server, model_state, tmp_path):
    result = _base(tmp_path, model_server, model_state)
    payload = result["record"]["payload"]
    assert payload["stage"] == "base"
    assert payload["plan"] == {}
    confirmed = confirm_statement(
        result["digests"]["review_id"], store=Store(tmp_path / "base.sqlite3")
    )
    assert confirmed["status"] == "confirmed"


def test_per_field_environment_overrides_and_clear(tmp_path, monkeypatch):
    monkeypatch.setenv("SALARY_BENCHMARK_DB", str(tmp_path / "settings.sqlite3"))
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    save_settings("https://saved.example/v1", "saved-model", "saved-key")
    assert effective_config().base_url == "https://saved.example/v1"
    assert settings_view()["fields"]["base_url"]["source"] == "database"
    apply_env()
    assert settings_view()["fields"]["api_key"]["source"] == "database"
    monkeypatch.setenv("LLM_BASE_URL", "https://env.example/v1")
    assert effective_config().base_url == "https://env.example/v1"
    assert settings_view()["fields"]["base_url"]["source"] == "environment"
    assert settings_view()["fields"]["model"]["source"] == "database"
    clear_key()
    view = settings_view()
    assert view["fields"]["api_key"]["has_key"] is False
    assert view["fields"]["api_key"]["source"] == "none"
    assert view["saved"]["base_url"] == "https://saved.example/v1"


def test_clear_keeps_explicit_environment_key(tmp_path, monkeypatch):
    monkeypatch.setenv("SALARY_BENCHMARK_DB", str(tmp_path / "settings-env.sqlite3"))
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.setenv("LLM_API_KEY", "env-only-key")
    save_settings("https://saved.example/v1", "saved-model", "saved-key")
    assert effective_config().api_key == "env-only-key"
    clear_key()
    view = settings_view()
    assert view["fields"]["api_key"]["source"] == "environment"
    assert view["fields"]["api_key"]["has_key"] is True
    assert effective_config().api_key == "env-only-key"


def test_http_transport_omits_empty_bearer(model_server, model_state):
    model_state.payload = valid_output(build_facts(sample_case()))
    transport = HttpTransport(ModelConfig(model_server, "synthetic", ""))
    transport.complete([{"role": "user", "content": "{}"}])
    assert "authorization" not in model_state.last_headers


def test_confirm_idempotent_after_full_validation(model_server, model_state, tmp_path):
    result = _base(tmp_path, model_server, model_state)
    db = tmp_path / "base.sqlite3"
    first = confirm_statement(result["digests"]["review_id"], store=Store(db))
    second = confirm_statement(result["digests"]["review_id"], store=Store(db))
    assert first["status"] == second["status"] == "confirmed"
    assert first["updated_at"] == second["updated_at"]
    assert json.dumps(first["payload"], ensure_ascii=False) == json.dumps(
        second["payload"], ensure_ascii=False
    )