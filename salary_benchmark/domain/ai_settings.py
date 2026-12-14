"""BYOK runtime model settings for salary-benchmark (single-row SQLite).

Resolution is intentionally per field and happens on every call:
non-empty ``LLM_*`` environment values win for that field; otherwise the
saved SQLite value is used.  Nothing is copied into ``os.environ``.
"""

from __future__ import annotations

import base64
import hashlib
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from salary_benchmark.domain.model import ModelConfig, ModelConfigError, probe_model
from salary_benchmark.domain.store import db_path

ModelError = ModelConfigError
ModelNotConfigured = ModelConfigError


def _secret() -> bytes:
    salt = os.getenv("SALARY_BENCHMARK_SETTINGS_SECRET", "salary-benchmark-local-settings")
    return hashlib.sha256(salt.encode("utf-8")).digest()


def _xor(data: bytes) -> bytes:
    key = _secret()
    return bytes(byte ^ key[index % len(key)] for index, byte in enumerate(data))


def seal(value: str) -> str:
    nonce = uuid.uuid4().bytes
    return "v1:" + base64.urlsafe_b64encode(nonce + _xor(value.encode("utf-8"))).decode("ascii")


def unseal(token: str) -> str:
    if not token.startswith("v1:"):
        raise ValueError("unsupported sealed key format")
    raw = base64.urlsafe_b64decode(token[3:].encode("ascii"))
    if len(raw) < 17:
        raise ValueError("sealed key is truncated")
    return _xor(raw[16:]).decode("utf-8")


def mask_key(value: str) -> str:
    if not value:
        return ""
    return "••••" + (value[-4:] if len(value) >= 4 else value)


class SettingsStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or db_path()
        if self.path.parent != Path("."):
            self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ai_settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    base_url TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    key_sealed TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT ''
                )
                """
            )
            conn.execute("INSERT OR IGNORE INTO ai_settings (id, updated_at) VALUES (1, '')")
            conn.commit()

    def _row(self) -> tuple[str, str, str, str]:
        with sqlite3.connect(self.path) as conn:
            row = conn.execute(
                "SELECT base_url, model, key_sealed, updated_at FROM ai_settings WHERE id = 1"
            ).fetchone()
        return row or ("", "", "", "")

    def save(self, base_url: str, model: str, api_key: str | None) -> dict[str, Any]:
        sealed = self._row()[2]
        if api_key is not None and api_key.strip():
            sealed = seal(api_key.strip())
        stamp = datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(self.path) as conn:
            conn.execute(
                "UPDATE ai_settings SET base_url = ?, model = ?, key_sealed = ?, updated_at = ? "
                "WHERE id = 1",
                (base_url.strip(), model.strip(), sealed, stamp),
            )
            conn.commit()
        return self.view()

    def clear_key(self) -> dict[str, Any]:
        stamp = datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(self.path) as conn:
            conn.execute(
                "UPDATE ai_settings SET key_sealed = '', updated_at = ? WHERE id = 1",
                (stamp,),
            )
            conn.commit()
        return self.view()

    def resolved(self) -> dict[str, Any]:
        base_url, model, sealed, updated = self._row()
        try:
            saved_key = unseal(sealed) if sealed else ""
        except ValueError:
            saved_key = ""
        saved = {"base_url": base_url, "model": model, "api_key": saved_key}

        def pick(env_name: str, saved_value: str) -> dict[str, str]:
            env_value = os.getenv(env_name, "").strip()
            if env_value:
                return {"value": env_value, "source": "environment"}
            if saved_value:
                return {"value": saved_value, "source": "database"}
            return {"value": "", "source": "none"}

        fields = {
            "base_url": pick("LLM_BASE_URL", saved["base_url"]),
            "model": pick("LLM_MODEL", saved["model"]),
            "api_key": pick("LLM_API_KEY", saved["api_key"]),
        }
        timeout = os.getenv("LLM_TIMEOUT_SECONDS", "").strip()
        return {
            "base_url": fields["base_url"]["value"],
            "model": fields["model"]["value"],
            "api_key": fields["api_key"]["value"],
            "timeout_seconds": timeout or "30",
            "fields": fields,
            "saved": saved,
            "updated_at": updated,
        }

    def view(self) -> dict[str, Any]:
        resolved = self.resolved()
        fields = resolved["fields"]
        overall = (
            "environment"
            if any(fields[name]["source"] == "environment" for name in fields)
            else "database"
            if any(fields[name]["source"] == "database" for name in fields)
            else "none"
        )
        key = fields["api_key"]["value"]
        saved_key = resolved["saved"]["api_key"]
        return {
            "base_url": resolved["base_url"],
            "model": resolved["model"],
            "key_masked": mask_key(key),
            "has_key": bool(key),
            "updated_at": resolved["updated_at"],
            "source": overall,
            "fields": {
                "base_url": {
                    "source": fields["base_url"]["source"],
                    "value": resolved["base_url"],
                    "saved": resolved["saved"]["base_url"],
                },
                "model": {
                    "source": fields["model"]["source"],
                    "value": resolved["model"],
                    "saved": resolved["saved"]["model"],
                },
                "api_key": {
                    "source": fields["api_key"]["source"],
                    "masked": mask_key(key),
                    "saved_masked": mask_key(saved_key),
                    "has_key": bool(key),
                },
                "timeout_seconds": {
                    "source": "environment"
                    if os.getenv("LLM_TIMEOUT_SECONDS", "").strip()
                    else "default",
                    "value": resolved["timeout_seconds"],
                },
            },
            "saved": {
                "base_url": resolved["saved"]["base_url"],
                "model": resolved["saved"]["model"],
                "key_masked": mask_key(saved_key),
            },
        }


def save_settings(base_url: str, model: str, api_key: str | None = None) -> dict[str, Any]:
    if not base_url.strip() or not model.strip():
        raise ValueError("base_url 与 model 均不能为空")
    return SettingsStore().save(base_url, model, api_key)


def clear_key() -> dict[str, Any]:
    return SettingsStore().clear_key()


def settings_view() -> dict[str, Any]:
    return SettingsStore().view()


def effective_config() -> ModelConfig:
    resolved = SettingsStore().resolved()
    if not resolved["base_url"] or not resolved["model"]:
        raise ModelNotConfigured("LLM_BASE_URL and LLM_MODEL must be configured")
    raw_timeout = resolved["timeout_seconds"]
    try:
        timeout = float(raw_timeout)
    except ValueError as exc:
        raise ModelConfigError("LLM_TIMEOUT_SECONDS must be numeric") from exc
    return ModelConfig(
        base_url=resolved["base_url"].rstrip("/"),
        model=resolved["model"],
        api_key=resolved["api_key"],
        timeout_seconds=timeout,
    )


def probe_saved() -> dict[str, Any]:
    config = effective_config()
    result = probe_model(config)
    if result.get("status") == "failed":
        raise ModelError(str(result.get("detail", "probe failed")))
    return result


def apply_env() -> None:
    """Compatibility no-op: configuration is resolved at each call.

    Keeping the symbol avoids breaking older imports, but it never mutates
    ``os.environ`` and never carries a saved key into another process path.
    """
    return None