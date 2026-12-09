# AegisFlow — Autonomous Multi-Agent Ops & Incident Orchestrator (`zyrelyx-global-ai-hackathon`)

> **AI Coding Assistant Disclosure:** Built with assistance from Google Antigravity (Gemini 4 Hydrogen).

## Architecture (Built for Technical Depth, State/Memory & Guardrails)

- **5-Agent Pipeline (`aegisflow/orchestrator.py`)**: `LogParserAgent` -> `TelemetryToolAgent` -> `MemoryRetrievalAgent` -> `RootCauseHypothesisAgent` -> `PolicyGuardrailAgent` / `RunbookExecutorAgent`.
- **SQLite Persistent State & Incident Memory (`aegisflow/memory.py`)**: Stores historical incident precedents and full multi-agent execution traces (`runs` table) for deterministic auditability.
- **Fault-Tolerant Tool Execution (`aegisflow/tools.py`)**: Bounded retries, threshold `CircuitBreaker`, and strict `PolicyGuardrail` blocking destructive operations (`drop_primary_database`) without explicit human break-glass approval.
- **Optional Gemini 4 Enhancement**: Uses `google-genai` (`gemini-4-hydrogen`) when `GEMINI_API_KEY` is configured while running reliably offline/locally with zero required keys.

## Quick Start

```bash
python -m aegisflow.server --port 8768
# Open http://127.0.0.1:8768

pytest -v
```
