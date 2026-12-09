"""Multi-agent orchestration loop for AegisFlow with bounded steps, memory, and guardrails."""

from __future__ import annotations

import os
import time
import uuid
from typing import Any

from .memory import IncidentMemoryStore
from .tools import ToolExecutor

MAX_AGENT_STEPS = 8

SCENARIO_PRESETS: dict[str, dict[str, str]] = {
    "db_pool": {
        "service": "payments-api",
        "severity": "SEV-1",
        "log_text": "2026-12-09T16:00Z ERROR payments-api: SQLSTATE 53300 connection pool exhausted across 18 checkout workers after retry storm.",
    },
    "canary_oom": {
        "service": "gateway-edge",
        "severity": "SEV-1",
        "log_text": "2026-12-09T16:04Z CRITICAL gateway-edge: Pod canary-v412 OOMKilled (exit 137) after gzip buffer growth.",
    },
    "auth_429": {
        "service": "auth-service",
        "severity": "SEV-2",
        "log_text": "2026-12-09T16:08Z WARN auth-service: Upstream OIDC returned 429 rate limit exceeded on token introspection.",
    },
}


class AegisOrchestrator:
    """Coordinates 5 specialist agents over bounded orchestration loops with SQLite memory."""

    def __init__(self, store: IncidentMemoryStore, executor: ToolExecutor | None = None) -> None:
        self.store = store
        self.executor = executor or ToolExecutor()

    def handle_incident(
        self,
        *,
        service: str,
        severity: str,
        log_text: str,
        proposed_override_action: str | None = None,
        simulate_transient_flake: bool = False,
        auto_mitigate: bool = True,
    ) -> dict[str, Any]:
        """Run full multi-agent incident triage, root-cause synthesis, guardrail check, and mitigation."""
        t0 = time.perf_counter()
        run_id = f"RUN-{uuid.uuid4().hex[:8].upper()}"
        trace: list[dict[str, Any]] = []

        # Step 1: LogParserAgent
        signatures = [
            kw
            for kw in ("connection pool exhausted", "oomkilled", "429 rate limit", "timeout", "deadlock")
            if kw in log_text.lower()
        ]
        trace.append(
            {
                "step": 1,
                "agent": "LogParserAgent",
                "action": "extract_signatures",
                "detail": f"Service={service}, severity={severity}, matched={signatures or ['generic_anomaly']}",
            }
        )

        # Step 2: Tool Telemetry Collection (with retry support)
        telemetry = self.executor.execute(
            "collect_service_metrics",
            {
                "service": service,
                "log_text": log_text,
                "simulate_transient_flake": simulate_transient_flake,
            },
        )
        trace.append(
            {
                "step": 2,
                "agent": "TelemetryToolAgent",
                "action": "collect_service_metrics",
                "detail": f"ok={telemetry['ok']} attempts={telemetry['attempts']} out={telemetry.get('output')}",
            }
        )

        # Step 3: MemoryRetrievalAgent (SQLite)
        precedents = self.store.find_precedents(service, log_text)
        trace.append(
            {
                "step": 3,
                "agent": "MemoryRetrievalAgent",
                "action": "query_sqlite_precedents",
                "detail": f"Found {len(precedents)} historical precedent(s).",
            }
        )

        # Step 4: RootCauseHypothesisAgent
        if precedents:
            top = precedents[0]
            root_cause = top["root_cause"]
            recommended_action = top["safe_action"]
            confidence = round(min(0.96, 0.55 + 0.4 * top["similarity"]), 2)
        else:
            root_cause = f"Elevated error rate in {service} without exact historical match; isolate recent rollout."
            recommended_action = "canary_rollback_to_stable"
            confidence = 0.64

        if os.getenv("GEMINI_API_KEY"):
            root_cause = self._optional_gemini_refine(service, log_text, root_cause)

        trace.append(
            {
                "step": 4,
                "agent": "RootCauseHypothesisAgent",
                "action": "synthesize_rca",
                "detail": f"confidence={confidence} root_cause='{root_cause}'",
            }
        )

        # Step 5: PolicyGuardrailAgent + RunbookExecutorAgent
        chosen_action = proposed_override_action or recommended_action
        status = "TRIAGED_ONLY"
        mitigation_result: dict[str, Any] | None = None

        if auto_mitigate:
            mitigation_result = self.executor.execute(chosen_action, {"service": service}, allow_destructive=False)
            if mitigation_result.get("blocked"):
                status = "BLOCKED_BY_GUARDRAIL"
                trace.append(
                    {
                        "step": 5,
                        "agent": "PolicyGuardrailAgent",
                        "action": f"block:{chosen_action}",
                        "detail": mitigation_result["reason"],
                    }
                )
            elif mitigation_result.get("ok"):
                status = "MITIGATED_AND_VERIFIED"
                trace.append(
                    {
                        "step": 5,
                        "agent": "RunbookExecutorAgent",
                        "action": f"execute:{chosen_action}",
                        "detail": f"Applied safe runbook in {mitigation_result['attempts']} attempt(s): {mitigation_result['output']['verification']}",
                    }
                )
            else:
                status = "MITIGATION_FAILED"
                trace.append(
                    {
                        "step": 5,
                        "agent": "RunbookExecutorAgent",
                        "action": f"failed:{chosen_action}",
                        "detail": mitigation_result.get("reason", "Execution failed"),
                    }
                )

        assert len(trace) <= MAX_AGENT_STEPS
        self.store.save_run(run_id, service, severity, status, confidence, root_cause, trace)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        return {
            "run_id": run_id,
            "service": service,
            "severity": severity,
            "status": status,
            "confidence": confidence,
            "root_cause": root_cause,
            "recommended_action": recommended_action,
            "precedents": precedents,
            "telemetry": telemetry,
            "mitigation_result": mitigation_result,
            "trace": trace,
            "latency_ms": elapsed_ms,
        }

    def _optional_gemini_refine(self, service: str, log_text: str, draft_rca: str) -> str:
        try:
            from google import genai  # type: ignore

            client = genai.Client()
            out = client.interactions.create(
                model="gemini-4-hydrogen",
                input=f"Refine this incident root cause into 1 crisp sentence for {service}: {draft_rca}\nLog: {log_text[:400]}",
            )
            return (out.output_text or "").strip() or draft_rca
        except Exception:
            return draft_rca
