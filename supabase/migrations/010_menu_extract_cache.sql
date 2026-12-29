-- BiteMe.ai B5 — Document AI Extract cache by image hash (ARCHITECTURE-v3.1 §4.2 "menu extraction by image hash").
-- Requires 006-009. Idempotent. Service-only (RLS on, no policy): holds normalised menu items, no user data.
create table if not exists public.menu_extract_cache (
  image_sha256 text not null,
  schema_version text not null,                    -- extraction schema version, e.g. 'menu_v1'
  mode text not null,                              -- Document AI mode used ('basic' | 'advanced')
  items jsonb not null,                            -- normalised items (MenuItemReview fields minus page_no/ids)
  job_id text,                                     -- the Extract job that produced it (debugging)
  hits int not null default 0,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  primary key (image_sha256, schema_version, mode)
);
create index if not exists menu_extract_cache_expiry on public.menu_extract_cache(expires_at);
alter table public.menu_extract_cache enable row level security;
