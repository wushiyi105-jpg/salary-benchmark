"""Model transport, prompt and parsing tests against a synthetic HTTP server."""
from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from salary_benchmark.domain.ai_settings import effective_config
from salary_benchmark.domain.facts import build_facts
from salary_benchmark.domain.model import (
    HttpTransport,
    ModelConfig,
    ModelConfigError,
    ModelHTTPError,
    ModelOutputError,
    build_messages,
    parse_envelope,
    parse_output,
)
from tests.conftest import ModelState, envelope, sample_case
from tests.fixture_model import valid_output


def _config(base_url: str) -> ModelConfig:
    return ModelConfig(base_url=base_url, model="synthetic", api_key="test", timeout_seconds=5)


def test_messages_carry_deterministic_facts() -> None:
    facts = build_facts(copy.deepcopy(sample_case()))
    messages = build_messages(facts)
    assert messages[0]["role"] == "system"
    assert "不得改写" in messages[0]["content"]
    assert "城市系数" in messages[0]["content"]
    user = messages[1]["content"]
    assert '"recommended_n": 7' in user
    assert "供应链数据分析师" in user
    assert "低于 P25" in user


def test_parse_envelope_plain_json() -> None:
    payload = valid_output(build_facts(copy.deepcopy(sample_case())))
    parsed = parse_envelope(envelope(payload))
    assert parsed["sample_rows"][0]["sample_id"] == "S-01"


def test_parse_envelope_fenced_json() -> None:
    payload: dict[str, Any] = {"summary": "x"}
    envelope_obj = envelope(payload)
    content = "```json\n" + json.dumps(payload, ensure_ascii=False) + "\n```"
    envelope_obj["choices"][0]["message"]["content"] = content
    assert parse_envelope(envelope_obj) == payload


def test_parse_envelope_allows_trailing_text_only_when_requested() -> None:
    payload: dict[str, Any] = {"summary": "x"}
    envelope_obj = envelope(payload)
    envelope_obj["choices"][0]["message"]["content"] = json.dumps(payload) + "\n说明文字"
    with pytest.raises(ModelOutputError, match="not JSON"):
        parse_envelope(envelope_obj)
    assert parse_envelope(envelope_obj, allow_trailing=True) == payload


def test_parse_envelope_rejects_missing_choices() -> None:
    with pytest.raises(ModelOutputError, match="choices"):
        parse_envelope({"choices": []})


def test_parse_envelope_rejects_bad_content() -> None:
    with pytest.raises(ModelOutputError, match="not JSON"):
        parse_envelope({"choices": [{"message": {"content": "not-json"}}]})


def test_parse_output_rejects_missing_keys() -> None:
    with pytest.raises(ModelOutputError, match="missing"):
        parse_output({"summary": "x"})


def test_parse_output_rejects_extra_keys() -> None:
    payload = valid_output(build_facts(copy.deepcopy(sample_case())))
    payload["p50"] = 28.0
    with pytest.raises(ModelOutputError, match="unexpected"):
        parse_output(payload)


def test_parse_output_rejects_empty_rows() -> None:
    payload = valid_output(build_facts(copy.deepcopy(sample_case())))
    payload["sample_rows"] = []
    with pytest.raises(ModelOutputError, match="sample_rows"):
        parse_output(payload)


def test_parse_output_allows_empty_excluded() -> None:
    payload = valid_output(build_facts(copy.deepcopy(sample_case())))
    payload["excluded"] = []
    assert parse_output(payload)["excluded"] == []


def test_config_requires_saved_or_env(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SALARY_BENCHMARK_DB", str(tmp_path / "settings.sqlite3"))
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    with pytest.raises(ModelConfigError):
        effective_config()


def test_config_rejects_bad_timeout(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SALARY_BENCHMARK_DB", str(tmp_path / "settings-timeout.sqlite3"))
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("LLM_MODEL", "synthetic")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "abc")
    with pytest.raises(ModelConfigError, match="numeric"):
        effective_config()


def test_transport_posts_once(model_server: str, model_state: ModelState) -> None:
    facts = build_facts(copy.deepcopy(sample_case()))
    model_state.payload = valid_output(facts)
    transport = HttpTransport(_config(model_server))
    parsed = transport.complete(build_messages(facts))
    assert parsed["summary"]
    assert transport.requests == 1
    assert model_state.requests == 1
    assert model_state.last_messages[0]["role"] == "system"


def test_transport_http_error_is_explicit(
    model_server: str, model_state: ModelState
) -> None:
    model_state.status = 500
    transport = HttpTransport(_config(model_server))
    with pytest.raises(ModelHTTPError, match="500"):
        transport.complete(build_messages(build_facts(copy.deepcopy(sample_case()))))
