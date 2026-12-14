"""Actual artifact evidence for salary-benchmark SB-R1/SB-R2/SB-R3.

The test uses only loopback HTTP servers and synthetic data.  It writes the
same input, complete model exchanges, tool feedback, plan, edited/confirmed
objects and raw-byte manifest that the review asks for.  A one-byte mutation
is checked against the manifest, never hard-coded.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from salary_benchmark.domain.ai_settings import clear_key, save_settings, settings_view
from salary_benchmark.domain.engine import (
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


class ModelState:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.queue: list[dict[str, Any]] = []
        self.requests: list[dict[str, Any]] = []
        self.responses: list[dict[str, Any]] = []

    def enqueue(self, item: dict[str, Any]) -> None:
        self.queue.append(item)


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        body = json.loads(raw.decode("utf-8"))
        state: ModelState = self.server.state  # type: ignore[attr-defined]
        state.requests.append(
            {
                "path": self.path,
                "headers": {
                    key.lower(): value
                    for key, value in self.headers.items()
                    if key.lower() in {"authorization", "content-type"}
                },
                "body": body,
            }
        )
        payload = state.queue.pop(0) if state.queue else state.payload
        response = {
            "id": "chatcmpl-synthetic",
            "object": "chat.completion",
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": json.dumps(payload, ensure_ascii=False),
                    },
                }
            ],
        }
        state.responses.append(response)
        encoded = json.dumps(response, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, *_args: Any) -> None:
        return


class SyntheticServer:
    def __init__(self, state: ModelState) -> None:
        self.state = state
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.state = state  # type: ignore[attr-defined]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _variant_output(facts: dict[str, Any]) -> dict[str, Any]:
    payload = copy.deepcopy(valid_output(facts))
    payload["summary"] += " 复核时仍按同一城市系数与推荐口径解释。"
    return payload


def _manifest(root: Path, names: list[str]) -> dict[str, Any]:
    files = []
    for name in names:
        raw = (root / name).read_bytes()
        files.append(
            {
                "path": name,
                "bytes": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
            }
        )
    return {
        "file_count": len(files),
        "total_bytes": sum(item["bytes"] for item in files),
        "files": files,
    }


def _verify_manifest(root: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    mismatches = []
    for item in manifest["files"]:
        raw = (root / item["path"]).read_bytes()
        if len(raw) != item["bytes"] or hashlib.sha256(raw).hexdigest() != item["sha256"]:
            mismatches.append(item["path"])
    return {
        "file_count": len(manifest["files"]),
        "total_bytes": sum(item["bytes"] for item in manifest["files"]),
        "mismatches": mismatches,
        "all_ok": not mismatches,
    }


def test_actual_artifact_evidence(tmp_path: Path, monkeypatch) -> None:
    root = Path(os.environ.get("SALARY_BENCHMARK_TEST_EVIDENCE", "evidence/test-evidence"))
    root.mkdir(parents=True, exist_ok=True)
    case = sample_case()
    facts = build_facts(case)
    output_a = valid_output(facts)
    output_b = _variant_output(facts)
    _write_json(root / "case.json", case)

    server_a = SyntheticServer(ModelState(output_a))
    server_b = SyntheticServer(ModelState(output_b))
    try:
        result_a = run_statement(
            case,
            transport=HttpTransport(ModelConfig(server_a.url, "synthetic-a", "key-a")),
            store=Store(tmp_path / "base-a.sqlite3"),
        )
        _write_json(root / "base-a-review.json", result_a)
        (root / "base-a-review.md").write_text(result_a["markdown"], encoding="utf-8")
        result_b = run_statement(
            case,
            transport=HttpTransport(ModelConfig(server_b.url, "synthetic-b", "key-b")),
            store=Store(tmp_path / "base-b.sqlite3"),
        )
        _write_json(root / "base-b-review.json", result_b)
        (root / "base-b-review.md").write_text(result_b["markdown"], encoding="utf-8")
        assert result_a["digests"]["final_sha256"] != result_b["digests"]["final_sha256"]
        assert result_a["output"] != result_b["output"]
        assert result_a["gate"]["passed"] and result_b["gate"]["passed"]

        agent_state = ModelState(output_a)
        agent_state.enqueue(
            {"action": "tool", "tool": "salary_overview", "args": {}, "reason": "先看总览"}
        )
        agent_state.enqueue(
            {
                "action": "tool",
                "tool": "sample_detail",
                "args": {"sample_id": "S-99"},
                "reason": "故意读取不存在样本，验证失败恢复",
            }
        )
        agent_state.enqueue(
            {
                "action": "tool",
                "tool": "caliber_detail",
                "args": {"code": "B"},
                "reason": "看跨城口径",
            }
        )
        agent_state.enqueue({"action": "final", "output": output_a, "reason": "组织分位结论"})
        agent_server = SyntheticServer(agent_state)
        try:
            agent = run_agent_card(
                case,
                transport=HttpTransport(ModelConfig(agent_server.url, "synthetic-agent", "key-a")),
                store=Store(tmp_path / "agent.sqlite3"),
            )
        finally:
            agent_server.close()
        _write_json(root / "agent-http-exchanges.json", {
            "requests": agent_state.requests,
            "responses": agent_state.responses,
        })
        _write_json(root / "agent-plan.json", agent["record"]["payload"]["plan"])
        _write_json(root / "agent-review.json", agent)
        (root / "agent-review.md").write_text(agent["markdown"], encoding="utf-8")
        failed = [item for item in agent["record"]["payload"]["plan"]["trace"] if not item["ok"]]
        assert failed and "ToolArgumentError" in failed[0]["error"]
        _write_json(root / "failure-recovery.json", {
            "failed_step": failed[0],
            "continued_after_failure": True,
            "trace": agent["record"]["payload"]["plan"]["trace"],
            "final_status": agent["status"],
            "review_id": agent["digests"]["review_id"],
            "final_sha256": agent["digests"]["final_sha256"],
        })

        before = copy.deepcopy(agent["output"])
        edited = apply_edits(
            agent["digests"]["review_id"],
            {"summary": before["summary"] + " 复核时保持同一口径。"},
            store=Store(tmp_path / "agent.sqlite3"),
        )
        _write_json(root / "edit-before.json", before)
        _write_json(root / "edit-after.json", edited["output"])
        _write_json(root / "edit-log.json", edited["edits"])
        _write_json(root / "edit-review.json", edited)
        assert edited["record"]["payload"]["plan"] == agent["record"]["payload"]["plan"]
        assert edited["record"]["payload"]["original_output"] == agent["output"]
        assert edited["edits"][0]["before"] != edited["edits"][0]["after"]
        confirmed = confirm_statement(
            edited["digests"]["review_id"], store=Store(tmp_path / "agent.sqlite3")
        )
        _write_json(root / "confirm-review.json", confirmed)
        (root / "confirm-review.md").write_text(confirmed["markdown"], encoding="utf-8")
        assert confirmed["status"] == "confirmed"

        live = _live_byok(tmp_path, monkeypatch, case, output_a, output_b)
        _write_json(root / "live-byok.json", live)

        core = [
            "case.json",
            "base-a-review.json",
            "base-b-review.json",
            "agent-http-exchanges.json",
            "agent-plan.json",
            "agent-review.json",
            "agent-review.md",
            "edit-before.json",
            "edit-after.json",
            "edit-log.json",
            "edit-review.json",
            "confirm-review.json",
            "confirm-review.md",
            "failure-recovery.json",
            "live-byok.json",
        ]
        manifest = _manifest(root, core)
        _write_json(root / "manifest.json", manifest)
        verification = _verify_manifest(root, manifest)
        _write_json(root / "manifest-verification.json", verification)
        assert verification["all_ok"] is True

        source = root / "agent-plan.json"
        raw = bytearray(source.read_bytes())
        raw[len(raw) // 2] ^= 1
        tampered = root / "agent-plan.tampered.json"
        tampered.write_bytes(bytes(raw))
        expected = next(item for item in manifest["files"] if item["path"] == "agent-plan.json")
        actual = hashlib.sha256(tampered.read_bytes()).hexdigest()
        tamper = {
            "file": "agent-plan.json",
            "expected_sha256": expected["sha256"],
            "actual_sha256": actual,
            "detected": actual != expected["sha256"],
            "mismatches": 1 if actual != expected["sha256"] else 0,
        }
        _write_json(root / "tamper.json", tamper)
        assert tamper["detected"] is True and tamper["mismatches"] == 1
    finally:
        server_a.close()
        server_b.close()


def _live_byok(
    tmp_path: Path,
    monkeypatch,
    case: dict[str, Any],
    output_a: dict[str, Any],
    output_b: dict[str, Any],
) -> dict[str, Any]:
    db = tmp_path / "live-byok.sqlite3"
    monkeypatch.setenv("SALARY_BENCHMARK_DB", str(db))
    for name in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY", "LLM_TIMEOUT_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    state_a = ModelState(output_a)
    state_b = ModelState(output_b)
    server_a = SyntheticServer(state_a)
    server_b = SyntheticServer(state_b)
    observed: list[dict[str, Any]] = []
    try:
        save_settings(server_a.url, "synthetic-a", "saved-key-a")
        run_statement(case, store=Store(tmp_path / "live-a.sqlite3"))
        observed.append({
            "case": "saved_a",
            "authorization": state_a.requests[-1]["headers"].get("authorization"),
            "base": state_a.requests[-1]["body"].get("model"),
        })
        assert state_a.requests[-1]["headers"].get("authorization") == "Bearer saved-key-a"

        save_settings(server_b.url, "synthetic-b", "saved-key-b")
        run_statement(case, store=Store(tmp_path / "live-b.sqlite3"))
        observed.append({
            "case": "saved_b",
            "authorization": state_b.requests[-1]["headers"].get("authorization"),
            "base": state_b.requests[-1]["body"].get("model"),
        })
        assert state_b.requests[-1]["headers"].get("authorization") == "Bearer saved-key-b"

        clear_key()
        run_statement(case, store=Store(tmp_path / "live-clear.sqlite3"))
        observed.append({
            "case": "cleared",
            "authorization": state_b.requests[-1]["headers"].get("authorization"),
            "base": state_b.requests[-1]["body"].get("model"),
        })
        assert state_b.requests[-1]["headers"].get("authorization") is None

        monkeypatch.setenv("LLM_BASE_URL", server_a.url)
        monkeypatch.setenv("LLM_MODEL", "env-model")
        monkeypatch.setenv("LLM_API_KEY", "env-key")
        view = settings_view()
        run_statement(case, store=Store(tmp_path / "live-env.sqlite3"))
        observed.append({
            "case": "environment",
            "authorization": state_a.requests[-1]["headers"].get("authorization"),
            "base": state_a.requests[-1]["body"].get("model"),
            "sources": {
                name: view["fields"][name]["source"]
                for name in ("base_url", "model", "api_key")
            },
        })
        assert state_a.requests[-1]["headers"].get("authorization") == "Bearer env-key"
        assert state_a.requests[-1]["body"].get("model") == "env-model"
        assert view["fields"]["base_url"]["source"] == "environment"
        assert view["fields"]["api_key"]["source"] == "environment"
        return {
            "synthetic": True,
            "observed": observed,
            "saved_a_uses_key_a": observed[0]["authorization"] == "Bearer saved-key-a",
            "saved_b_uses_key_b": observed[1]["authorization"] == "Bearer saved-key-b",
            "clear_sends_no_bearer": observed[2]["authorization"] is None,
            "environment_overrides_saved_base": observed[3]["base"] == "env-model",
            "environment_key_is_used": observed[3]["authorization"] == "Bearer env-key",
        }
    finally:
        server_a.close()
        server_b.close()