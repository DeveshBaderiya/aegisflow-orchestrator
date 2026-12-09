"""Persistent SQLite state, incident memory, and execution trace store."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any


class IncidentMemoryStore:
    """SQLite-backed store for historical incident precedents and live agent execution traces."""

    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path
        self._init_schema()
        self._seed_defaults()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS precedents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    service TEXT NOT NULL,
                    signature TEXT NOT NULL,
                    root_cause TEXT NOT NULL,
                    safe_action TEXT NOT NULL,
                    resolution_time_min INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    service TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    status TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    root_cause TEXT NOT NULL,
                    trace_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )

    def _seed_defaults(self) -> None:
        with self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM precedents").fetchone()[0]
            if count > 0:
                return
            conn.executemany(
                "INSERT INTO precedents (service, signature, root_cause, safe_action, resolution_time_min) VALUES (?, ?, ?, ?, ?)",
                [
                    (
                        "payments-api",
                        "connection pool exhausted",
                        "Unbounded checkout retries saturating PgBouncer connection pool",
                        "enable_read_replica_drain",
                        6,
                    ),
                    (
                        "gateway-edge",
                        "oomkilled",
                        "Canary release buffer leak in header compression middleware",
                        "canary_rollback_to_stable",
                        4,
                    ),
                    (
                        "auth-service",
                        "429 rate limit",
                        "Token introspection burst exceeding upstream OIDC quota",
                        "enable_jwks_local_cache",
                        5,
                    ),
                ],
            )

    def find_precedents(self, service: str, log_text: str) -> list[dict[str, Any]]:
        """Match current incident against historical incidents stored in SQLite."""
        lower = log_text.lower()
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM precedents").fetchall()
        matches: list[dict[str, Any]] = []
        for r in rows:
            score = 0.0
            if r["service"].lower() == service.lower():
                score += 0.45
            if r["signature"].lower() in lower:
                score += 0.55
            if score >= 0.45:
                matches.append(
                    {
                        "id": r["id"],
                        "service": r["service"],
                        "signature": r["signature"],
                        "root_cause": r["root_cause"],
                        "safe_action": r["safe_action"],
                        "similarity": round(min(1.0, score), 2),
                        "avg_mttr_min": r["resolution_time_min"],
                    }
                )
        matches.sort(key=lambda m: -m["similarity"])
        return matches

    def save_run(
        self,
        run_id: str,
        service: str,
        severity: str,
        status: str,
        confidence: float,
        root_cause: str,
        trace: list[dict[str, Any]],
    ) -> None:
        """Persist completed orchestration run and trace."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO runs (run_id, service, severity, status, confidence, root_cause, trace_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, service, severity, status, confidence, root_cause, json.dumps(trace)),
            )

    def list_runs(self, limit: int = 15) -> list[dict[str, Any]]:
        """Fetch recent incident runs from SQLite."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT run_id, service, severity, status, confidence, root_cause, trace_json, created_at "
                "FROM runs ORDER BY rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "run_id": r["run_id"],
                "service": r["service"],
                "severity": r["severity"],
                "status": r["status"],
                "confidence": r["confidence"],
                "root_cause": r["root_cause"],
                "trace": json.loads(r["trace_json"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]
