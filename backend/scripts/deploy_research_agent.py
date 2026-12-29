"""Stage, evaluate, promote the Nutrition research agent (B6 deploy gate).

  1. python -m scripts.deploy_research_agent --dsn $DB --stage
        builds the spec from code + active trusted_domains, creates/updates the STAGING agent, prints
        agent_id + agent_version
  2. python -m evals.nutrition_accuracy --dsn $DB --agent --agent-id <staging id> --agent-version <v>
        records eval_runs(suite='nutrition_accuracy_agent', agent_version=v, passed=…)
  3. python -m scripts.deploy_research_agent --dsn $DB --promote [--agent-id <prod id>]
        REFUSES unless the latest eval_runs row for this exact agent_version passed; then creates/updates the
        production agent, saves a version, deploys, uploads the KB. Set BITEME_RESEARCH_AGENT_ID and
        BITEME_RESEARCH_AGENT_VERSION from the output.
  --dry-run prints the spec, version and gate status only.

agent_version hashes prompt + tools + model + allowed domains + KB, so changing trusted_domains also needs a
new eval. REST paths: POST /v2/agents, POST /v2/agents/{id}/versions, POST /v2/agents/{id}/deploy are the ones
spike s07 uses; PATCH /v2/agents/{id} (update) and POST /v2/agents/{id}/knowledge (KB) are UNVERIFIED — confirm
against docs.sarvam.ai/managed-agents before the first real promote.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.agents import nutrition_research as spec_mod  # noqa: E402
from app.services.nutrition.rules import load_rules  # noqa: E402

EVAL_SUITE = "nutrition_accuracy_agent"


class GateClosed(Exception):
    pass


def current(conn, *, name: str) -> tuple[dict, list[dict], str]:
    spec = spec_mod.build_spec(spec_mod.active_domains(conn), name=name)
    kb = spec_mod.kb_documents(load_rules(conn))
    return spec, kb, spec_mod.agent_version(spec, kb)


def gate(conn, version: str) -> dict | None:
    """Latest eval for this exact version; it must have passed."""
    row = conn.execute("""select id, passed, metrics, created_at from public.eval_runs
                           where suite = %s and agent_version = %s order by created_at desc limit 1""",
                       (EVAL_SUITE, version)).fetchone()
    return row if row and row["passed"] else None


def apply(client, spec: dict, kb: list[dict], version: str, agent_id: str | None = None) -> str:
    if agent_id:
        client.request("PATCH", f"/v2/agents/{agent_id}", json=spec)                    # UNVERIFIED
    else:
        created = client.request("POST", "/v2/agents", json=spec)
        agent_id = created.get("id")
    client.request("POST", f"/v2/agents/{agent_id}/versions", json={"note": version})
    client.request("POST", f"/v2/agents/{agent_id}/deploy", json={})
    for doc in kb:
        client.request("POST", f"/v2/agents/{agent_id}/knowledge", json=doc)           # UNVERIFIED
    return agent_id


def deploy(conn, client, *, promote: bool, agent_id: str | None = None) -> dict:
    name = spec_mod.NAME if promote else spec_mod.STAGING_NAME
    spec, kb, version = current(conn, name=name)
    passed = gate(conn, version)
    if promote and passed is None:
        raise GateClosed(f"no passing {EVAL_SUITE} eval for agent_version {version}; stage + eval first")
    aid = apply(client, spec, kb, version, agent_id)
    return {"agent_id": aid, "agent_version": version, "target": name, "eval_run": passed and str(passed["id"])}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--stage", action="store_true")
    g.add_argument("--promote", action="store_true")
    g.add_argument("--dry-run", action="store_true")
    ap.add_argument("--agent-id")
    a = ap.parse_args()
    with psycopg.connect(a.dsn, row_factory=dict_row) as c:
        if a.dry_run:
            spec, kb, v = current(c, name=spec_mod.NAME)
            print(json.dumps({"agent_version": v, "gate_passed": gate(c, v) is not None, "spec": spec}, indent=1,
                             default=str))
            sys.exit(0)
        from app.providers.sarvam_managed_agents import ManagedAgentsClient
        client = ManagedAgentsClient(a.agent_id or "unset")
        try:
            out = deploy(c, client, promote=a.promote, agent_id=a.agent_id)
        except GateClosed as e:
            sys.exit(f"DEPLOY REFUSED: {e}")
        print(json.dumps(out, indent=1))
        if a.promote:
            print(f"BITEME_RESEARCH_AGENT_ID={out['agent_id']}\nBITEME_RESEARCH_AGENT_VERSION={out['agent_version']}")
