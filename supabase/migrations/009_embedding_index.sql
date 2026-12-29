-- BiteMe.ai v3.1 — vector index for EmbeddingGemma 2 (768 dims, documented; confirm with B0 s03).
-- Requires 007. Idempotent.
-- food_embeddings.embedding is an untyped `vector` so other models/dims can coexist. pgvector can only
-- index a fixed dimension, so the HNSW index is a partial EXPRESSION index per model:
--   (embedding::vector(768)) WHERE model = 'embeddinggemma-2'
-- Queries MUST use the same expression and predicate to hit it, e.g.
--   ... where entity_type = 'food' and model = 'embeddinggemma-2'
--   order by embedding::vector(768) <=> %(q)s::vector(768) limit 20
-- (app/db/repos/food_graph.py::FoodGraphRepo.search_embeddings builds exactly this.)

-- Guard: stored dims must match the vector.
do $$
begin
  if not exists (select 1 from pg_constraint where conname = 'food_embeddings_dims_match') then
    alter table public.food_embeddings
      add constraint food_embeddings_dims_match check (vector_dims(embedding) = dims);
  end if;
end $$;

create index if not exists food_embeddings_gemma2_hnsw
  on public.food_embeddings using hnsw ((embedding::vector(768)) vector_cosine_ops)
  where model = 'embeddinggemma-2';

create index if not exists food_embeddings_lookup
  on public.food_embeddings (entity_type, model);
