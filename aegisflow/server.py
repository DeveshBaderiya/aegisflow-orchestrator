"""HTTP server and REST API for AegisFlow Autonomous Ops Orchestrator."""

from __future__ import annotations

import argparse
import json
import mimetypes
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .memory import IncidentMemoryStore
from .orchestrator import SCENARIO_PRESETS, AegisOrchestrator

ROOT_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT_DIR / "web"


class AegisHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_json(self, payload: dict[str, Any], status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/api/runs":
            self._send_json({"runs": self.server.orchestrator.store.list_runs()})  # type: ignore[attr-defined]
            return

        rel = "index.html" if path == "/" else path.lstrip("/")
        target = (WEB_DIR / rel).resolve()
        if not str(target).startswith(str(WEB_DIR.resolve())) or not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        ctype, _ = mimetypes.guess_type(str(target))
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{ctype or 'application/octet-stream'}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0") or "0")
        body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
        orch: AegisOrchestrator = self.server.orchestrator  # type: ignore[attr-defined]

        if path == "/api/incident":
            preset = body.get("preset")
            if preset and preset in SCENARIO_PRESETS:
                spec = SCENARIO_PRESETS[preset]
                res = orch.handle_incident(
                    service=spec["service"],
                    severity=spec["severity"],
                    log_text=spec["log_text"],
                    proposed_override_action=body.get("proposed_override_action") or None,
                    simulate_transient_flake=bool(body.get("simulate_transient_flake", False)),
                )
            else:
                res = orch.handle_incident(
                    service=str(body.get("service", "payments-api")),
                    severity=str(body.get("severity", "SEV-2")),
                    log_text=str(body.get("log_text", "")),
                    proposed_override_action=body.get("proposed_override_action") or None,
                    simulate_transient_flake=bool(body.get("simulate_transient_flake", False)),
                )
            self._send_json(res)
            return

        self.send_error(HTTPStatus.NOT_FOUND, "Unknown endpoint")


class AegisHTTPServer(ThreadingHTTPServer):
    def __init__(self, addr: tuple[str, int], orchestrator: AegisOrchestrator) -> None:
        self.orchestrator = orchestrator
        super().__init__(addr, AegisHandler)


def main() -> None:
    parser = argparse.ArgumentParser(description="Start AegisFlow Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8768)
    args = parser.parse_args()

    store = IncidentMemoryStore(ROOT_DIR / "data" / "aegisflow.db")
    orch = AegisOrchestrator(store)
    server = AegisHTTPServer((args.host, args.port), orch)
    print(f"AegisFlow Orchestrator listening on http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


if __name__ == "__main__":
    main()
