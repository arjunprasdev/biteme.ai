"""Batch-embed foods and ingredients with EmbeddingGemma 2 into food_embeddings (B2).
Only rows whose content changed are re-embedded. Requires SARVAM_API_KEY. Confirm dims with B0 s03 first.
  python -m scripts.embed_foods --dsn $DB [--entity food|ingredient] [--batch 64] [--limit N]"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db.repos.food_graph import GEMMA2_MODEL, FoodGraphRepo  # noqa: E402


def content_for(entity: str, row: dict) -> str:
    """What gets embedded: name + aliases + family/cuisine (dishes) or name + group (ingredients)."""
    if entity == "food":
        parts = [row["name"], ", ".join(row.get("aliases") or []), row.get("family") or "", row.get("cuisine") or ""]
    else:
        parts = [row["canonical_name"], ", ".join(row.get("aliases") or []), row.get("food_group") or ""]
    return " | ".join(p for p in parts if p)


def pending(conn, entity: str, limit: int | None) -> list[dict]:
    table, name = ("foods", "f") if entity == "food" else ("ingredients", "i")
    rows = conn.execute(f"select {name}.* from public.{table} {name} order by {name}.id" +
                        (f" limit {int(limit)}" if limit else "")).fetchall()
    have = {r["entity_id"]: r["content"] for r in conn.execute(
        "select entity_id, content from public.food_embeddings where entity_type = %s and model = %s",
        (entity, GEMMA2_MODEL))}
    out = []
    for r in rows:
        c = content_for(entity, r)
        if have.get(str(r["id"])) != c:
            out.append({"id": r["id"], "content": c})
    return out


def run(conn, embedder, entity: str, batch: int, limit: int | None) -> int:
    repo, todo = FoodGraphRepo(conn), pending(conn, entity, limit)
    for i in range(0, len(todo), batch):
        chunk = todo[i:i + batch]
        for row, vec in zip(chunk, embedder.embed_documents([r["content"] for r in chunk])):
            repo.upsert_embedding(entity, row["id"], row["content"], vec)
        conn.commit()                                   # checkpoint per batch: a crash resumes where it stopped
    return len(todo)


if __name__ == "__main__":
    from app.providers.sarvam_embeddings import SarvamEmbeddings
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", required=True)
    ap.add_argument("--entity", choices=["food", "ingredient"], action="append")
    ap.add_argument("--batch", type=int, default=64)
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    with psycopg.connect(a.dsn, row_factory=dict_row) as c:
        for ent in a.entity or ["food", "ingredient"]:
            print(ent, "embedded:", run(c, SarvamEmbeddings(), ent, a.batch, a.limit))
