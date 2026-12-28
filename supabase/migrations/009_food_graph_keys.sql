-- BiteMe.ai v3.1 B2 — natural keys for the food-knowledge ingests. Requires 007. Idempotent.
-- (The pgvector HNSW index waits for the embedding dimension from the B0 spike: 010_embedding_index.sql.)

-- Products without a barcode (e.g. USDA Branded rows) are identified by their dataset code, so re-imports update
-- in place instead of duplicating.
create unique index if not exists products_source_code on public.products(source_id, source_code)
  where source_code is not null;

-- Resolve dataset codes (FDC ids, INDB/UK/US FCT codes) to ingredients during ingests and FNDDS recipe linking.
create index if not exists ingredient_nutrients_source_code on public.ingredient_nutrients(source_id, source_code)
  where source_code is not null;

-- The resolver searches dishes per source (INDB first, then USDA FNDDS).
create index if not exists foods_source on public.foods(source);
