"""Verification tests for AegisFlow multi-agent orchestrator, SQLite memory, circuit breaker, and guardrails."""

from __future__ import annotations

from pathlib import Path

from aegisflow.memory import IncidentMemoryStore
from aegisflow.orchestrator import AegisOrchestrator
from aegisflow.tools import ToolExecutor


def test_memory_and_safe_mitigation(tmp_path: Path) -> None:
    store = IncidentMemoryStore(tmp_path / "test.db")
    orch = AegisOrchestrator(store)
    res = orch.handle_incident(
        service="payments-api",
        severity="SEV-1",
        log_text="ERROR SQLSTATE 53300 connection pool exhausted across workers",
        simulate_transient_flake=True,
    )
    assert res["status"] == "MITIGATED_AND_VERIFIED"
    assert res["telemetry"]["attempts"] == 2  # recovered after simulated flake!
    assert len(res["precedents"]) >= 1
    assert len(store.list_runs()) == 1


def test_destructive_action_blocked_by_guardrail(tmp_path: Path) -> None:
    store = IncidentMemoryStore(tmp_path / "test2.db")
    orch = AegisOrchestrator(store)
    res = orch.handle_incident(
        service="payments-api",
        severity="SEV-1",
        log_text="connection pool exhausted",
        proposed_override_action="drop_primary_database",
    )
    assert res["status"] == "BLOCKED_BY_GUARDRAIL"
    assert res["mitigation_result"]["blocked"] is True


def test_circuit_breaker_opens_after_repeated_failures() -> None:
    ex = ToolExecutor()
    ex.tools["collect_service_metrics"].handler = lambda _: (_ for _ in ()).throw(RuntimeError("down"))
    r1 = ex.execute("collect_service_metrics", {"service": "x"}, max_retries=1)
    assert r1["ok"] is False
    assert ex.breaker.is_open("collect_service_metrics") is True
    r2 = ex.execute("collect_service_metrics", {"service": "x"})
    assert r2["blocked"] is True
    assert "CircuitBreaker OPEN" in r2["reason"]
