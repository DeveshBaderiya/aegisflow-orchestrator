"""Resilient tool registry with retries, backoff, circuit-breaker, and blast-radius policies."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


@dataclass(slots=True)
class ToolSpec:
    """Registered operational tool with risk classification."""

    name: str
    description: str
    risk_tier: str  # "read_only" | "safe_mitigation" | "destructive"
    handler: Callable[[dict[str, Any]], dict[str, Any]]


class CircuitBreaker:
    """Simple threshold circuit breaker guarding unstable external/ops tool endpoints."""

    def __init__(self, failure_threshold: int = 3) -> None:
        self.failure_threshold = failure_threshold
        self.failures: dict[str, int] = {}
        self.open_circuits: set[str] = set()

    def record_success(self, tool_name: str) -> None:
        self.failures[tool_name] = 0
        self.open_circuits.discard(tool_name)

    def record_failure(self, tool_name: str) -> None:
        self.failures[tool_name] = self.failures.get(tool_name, 0) + 1
        if self.failures[tool_name] >= self.failure_threshold:
            self.open_circuits.add(tool_name)

    def is_open(self, tool_name: str) -> bool:
        return tool_name in self.open_circuits


class ToolExecutor:
    """Executes registered operational tools with policy gating and retry telemetry."""

    def __init__(self) -> None:
        self.breaker = CircuitBreaker(failure_threshold=2)
        self._flaky_attempts: dict[str, int] = {}
        self.tools: dict[str, ToolSpec] = {
            "collect_service_metrics": ToolSpec(
                name="collect_service_metrics",
                description="Collect recent latency, error rate, and saturation snapshot.",
                risk_tier="read_only",
                handler=self._collect_metrics,
            ),
            "enable_read_replica_drain": ToolSpec(
                name="enable_read_replica_drain",
                description="Shift read traffic to healthy replica pool and cap retry burst.",
                risk_tier="safe_mitigation",
                handler=self._safe_mitigate,
            ),
            "canary_rollback_to_stable": ToolSpec(
                name="canary_rollback_to_stable",
                description="Route 100% traffic back to previous verified stable revision.",
                risk_tier="safe_mitigation",
                handler=self._safe_mitigate,
            ),
            "enable_jwks_local_cache": ToolSpec(
                name="enable_jwks_local_cache",
                description="Activate edge JWKS TTL cache to eliminate upstream 429 burst.",
                risk_tier="safe_mitigation",
                handler=self._safe_mitigate,
            ),
            "drop_primary_database": ToolSpec(
                name="drop_primary_database",
                description="Destructive schema reset (always blocked without human break-glass).",
                risk_tier="destructive",
                handler=self._safe_mitigate,
            ),
        }

    def _collect_metrics(self, args: dict[str, Any]) -> dict[str, Any]:
        svc = args.get("service", "unknown")
        # Simulate transient RPC flake on first attempt to verify retry handling
        if args.get("simulate_transient_flake"):
            n = self._flaky_attempts.get(svc, 0) + 1
            self._flaky_attempts[svc] = n
            if n == 1:
                raise RuntimeError("Transient telemetry timeout")
        return {
            "service": svc,
            "p99_latency_ms": 1420 if "pool" in args.get("log_text", "").lower() else 680,
            "error_rate_pct": 14.2,
            "active_replicas": 4,
        }

    def _safe_mitigate(self, args: dict[str, Any]) -> dict[str, Any]:
        return {
            "service": args.get("service"),
            "mitigation_applied": True,
            "post_check_error_rate_pct": 0.18,
            "verification": "Error rate dropped below 0.5% SLO threshold.",
        }

    def execute(
        self,
        tool_name: str,
        args: dict[str, Any],
        *,
        allow_destructive: bool = False,
        max_retries: int = 2,
    ) -> dict[str, Any]:
        spec = self.tools.get(tool_name)
        if spec is None:
            return {"ok": False, "blocked": True, "reason": f"Unregistered tool: {tool_name}", "attempts": 0}

        if spec.risk_tier == "destructive" and not allow_destructive:
            return {
                "ok": False,
                "blocked": True,
                "reason": "PolicyGuardrail blocked destructive operation without explicit human approval.",
                "attempts": 0,
            }

        if self.breaker.is_open(tool_name):
            return {
                "ok": False,
                "blocked": True,
                "reason": f"CircuitBreaker OPEN for {tool_name}; failing fast to protect system.",
                "attempts": 0,
            }

        attempts = 0
        last_err = ""
        for _ in range(max_retries + 1):
            attempts += 1
            try:
                out = spec.handler(args)
                self.breaker.record_success(tool_name)
                return {"ok": True, "blocked": False, "attempts": attempts, "output": out}
            except Exception as exc:
                last_err = str(exc)
                self.breaker.record_failure(tool_name)
                if self.breaker.is_open(tool_name):
                    break

        return {"ok": False, "blocked": False, "attempts": attempts, "reason": last_err}
