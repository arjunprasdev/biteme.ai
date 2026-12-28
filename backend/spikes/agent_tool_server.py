"""Local target for the Managed Agents Custom API check. Mirrors the planned /internal/agent-tools/{tool} route
(ARCHITECTURE-v3.1 §11.3): bearer token required, no user identifiers accepted, canned candidates returned. Every
request is appended to spikes/out/agent_tool_server.jsonl so the spike can record exactly what the hosted agent sent.

  cd backend && python -m spikes.agent_tool_server --token "$SPIKE_AGENT_TOOL_TOKEN" [--port 8787]
  # expose it:  ngrok http 8787   (or: npx cloudflared tunnel --url http://localhost:8787)
"""
from __future__ import annotations

import argparse
import hmac
import json
import os
from datetime import datetime, timezone

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from spikes._common import OUT

LOG = OUT / "agent_tool_server.jsonl"
USER_KEYS = {"user_id", "userid", "user", "email", "phone", "name_of_user"}
CANNED = {
    "lookup_indb": {"candidates": [{"id": "indb:SPIKE-1", "name": "Masala Dosa", "score": 0.93}]},
    "lookup_usda": {"candidates": [{"fdc_id": "SPIKE-FDC-1", "name": "Dosa, plain", "score": 0.71}]},
}


def create_app(token: str) -> FastAPI:
    app = FastAPI(title="BiteMe agent-tools spike")

    @app.api_route("/internal/agent-tools/{tool}", methods=["GET", "POST"])
    async def agent_tool(tool: str, request: Request) -> JSONResponse:
        raw = await request.body()
        try:
            body = json.loads(raw) if raw else None
        except ValueError:
            body = raw.decode(errors="replace")[:500]
        auth = request.headers.get("authorization", "")
        ok = hmac.compare_digest(auth, f"Bearer {token}")
        entry = {"ts": datetime.now(timezone.utc).isoformat(), "method": request.method, "path": request.url.path,
                 "query": dict(request.query_params), "header_names": sorted(request.headers.keys()),
                 "user_agent": request.headers.get("user-agent"), "bearer_ok": ok, "body": body}
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        if not ok:
            return JSONResponse({"error": {"code": "unauthorized", "message": "agent token required"}}, status_code=401)
        if isinstance(body, dict) and USER_KEYS & {k.lower() for k in body}:
            return JSONResponse({"error": {"code": "user_data_refused", "message": "no user identifiers"}},
                                status_code=400)
        if tool not in CANNED:
            return JSONResponse({"error": {"code": "unknown_tool", "message": tool}}, status_code=404)
        return JSONResponse(CANNED[tool])

    return app


def main() -> None:
    p = argparse.ArgumentParser(prog="python -m spikes.agent_tool_server")
    p.add_argument("--token", default=os.environ.get("SPIKE_AGENT_TOOL_TOKEN", ""))
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8787)
    a = p.parse_args()
    if not a.token:
        raise SystemExit("pass --token or set SPIKE_AGENT_TOOL_TOKEN (the same value goes to managed_agents)")
    uvicorn.run(create_app(a.token), host=a.host, port=a.port)


if __name__ == "__main__":
    main()
