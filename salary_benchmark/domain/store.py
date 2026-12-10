"""SQLite persistence for salary percentile statements."""
from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

DEFAULT_DB = "build/salary-benchmark.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS statements (
    review_id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL,
    input_sha256 TEXT NOT NULL,
    version INTEGER NOT NULL,
    status TEXT NOT NULL,
    sample_count INTEGER NOT NULL,
    p50 REAL NOT NULL,
    payload TEXT NOT NULL,
    markdown TEXT NOT NULL,
    edits TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_statements_input
    ON statements(case_id, input_sha256, version);
"""


def db_path(path: str | Path | None = None) -> Path:
    if path is not None:
        return Path(path)
    return Path(os.environ.get("SALARY_BENCHMARK_DB", DEFAULT_DB))


class Store:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = db_path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def upsert(self, record: dict[str, Any], markdown: str, edits: list[Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO statements (review_id, case_id, input_sha256, version, status,
                                        sample_count, p50, payload, markdown, edits, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(review_id) DO UPDATE SET
                    status = excluded.status,
                    sample_count = excluded.sample_count,
                    p50 = excluded.p50,
                    payload = excluded.payload,
                    markdown = excluded.markdown,
                    edits = excluded.edits,
                    updated_at = excluded.updated_at
                """,
                (
                    record["review_id"],
                    record["case_id"],
                    record["input_sha256"],
                    record["version"],
                    record["status"],
                    record["sample_count"],
                    record["p50"],
                    json.dumps(record["payload"], ensure_ascii=False),
                    markdown,
                    json.dumps(edits, ensure_ascii=False),
                    record["updated_at"],
                ),
            )

    def next_version(self, case_id: str, input_sha256: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT MAX(version) AS version FROM statements
                WHERE case_id = ? AND input_sha256 = ?
                """,
                (case_id, input_sha256),
            ).fetchone()
        return int(row["version"] or 0) + 1

    def get(self, review_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM statements WHERE review_id = ?", (review_id,)
            ).fetchone()
        return self._row(row) if row else None

    def get_by_input(self, case_id: str, input_sha256: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM statements WHERE case_id = ? AND input_sha256 = ?
                ORDER BY version DESC LIMIT 1
                """,
                (case_id, input_sha256),
            ).fetchone()
        return self._row(row) if row else None

    def list_statements(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM statements ORDER BY updated_at DESC, version DESC"
            ).fetchall()
        return [self._row(row) for row in rows]

    def summary(self) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS total,
                       SUM(CASE WHEN status = 'confirmed' THEN 1 ELSE 0 END) AS confirmed,
                       AVG(p50) AS avg_p50
                FROM statements
                """
            ).fetchone()
        average = row["avg_p50"]
        return {
            "statements": row["total"] or 0,
            "confirmed": row["confirmed"] or 0,
            "avg_p50": round(average, 1) if average is not None else 0.0,
        }

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "review_id": row["review_id"],
            "case_id": row["case_id"],
            "input_sha256": row["input_sha256"],
            "version": row["version"],
            "status": row["status"],
            "sample_count": row["sample_count"],
            "p50": row["p50"],
            "payload": json.loads(row["payload"]),
            "markdown": row["markdown"],
            "edits": json.loads(row["edits"]),
            "updated_at": row["updated_at"],
        }
