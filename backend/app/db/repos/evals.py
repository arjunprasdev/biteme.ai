"""Evaluation harness results (eval_runs, migration 008; service-only). One row per suite run, so releases can be
gated on the latest numbers and regressions are visible over time."""
from __future__ import annotations

from .base import J, Repo, inserted

COLS = "id::text, suite, model, prompt_version, agent_version, metrics, passed, notes, created_at"


class EvalRepo(Repo):
    async def record(self, suite: str, metrics: dict, *, passed: bool, model: str | None = None,
                     prompt_version: str | None = None, agent_version: str | None = None,
                     notes: str | None = None) -> dict:
        return inserted(await self.one(
            f"insert into eval_runs (suite, model, prompt_version, agent_version, metrics, passed, notes) "
            f"values (%s, %s, %s, %s, %s, %s, %s) returning {COLS}",
            (suite, model, prompt_version, agent_version, J(metrics), passed, notes)))

    async def latest(self, suite: str) -> dict | None:
        return await self.one(f"select {COLS} from eval_runs where suite=%s order by created_at desc limit 1", (suite,))
