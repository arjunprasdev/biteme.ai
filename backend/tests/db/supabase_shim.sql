-- Minimal stand-in for the Supabase-provided objects our migrations reference, so 001-009 can be
-- applied to a plain PostgreSQL 16 + pgvector for verification. NOT shipped to Supabase.
create extension if not exists vector;
create schema if not exists auth;
create schema if not exists storage;
create table if not exists auth.users (id uuid primary key default gen_random_uuid(), email text);
create or replace function auth.uid() returns uuid language sql stable
  as $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
create table if not exists storage.buckets (
  id text primary key, name text not null, public boolean default false,
  file_size_limit bigint, allowed_mime_types text[]);

-- pg_trgm stand-in (harness only; Supabase has the real extension). Same algorithm as pg_trgm:
-- lower-case, split on non-alphanumerics, pad each word '  w ', collect distinct 3-grams,
-- similarity = |A ∩ B| / |A ∪ B|. `%` uses the pg_trgm default threshold 0.3. No index support.
create or replace function public.show_trgm(t text) returns text[] language sql immutable as $$
  select coalesce(array_agg(distinct g), '{}') from (
    select substr('  ' || w || ' ', i, 3) as g
      from regexp_split_to_table(lower(coalesce(t, '')), '[^a-z0-9]+') as w,
           generate_series(1, length(w) + 1) as i
     where w <> '') s $$;
create or replace function public.similarity(a text, b text) returns real language sql immutable as $$
  select case when cardinality(x) + cardinality(y) = 0 then 0::real
              else (select count(*) from unnest(x) e where e = any(y))::real
                   / (cardinality(x) + cardinality(y) - (select count(*) from unnest(x) e where e = any(y)))::real end
    from (select public.show_trgm(a) x, public.show_trgm(b) y) t $$;
create or replace function public.trgm_match(a text, b text) returns boolean language sql immutable
  as $$ select public.similarity(a, b) >= 0.3 $$;
do $$ begin
  if not exists (select 1 from pg_operator where oprname = '%' and oprleft = 'text'::regtype and oprright = 'text'::regtype) then
    create operator public.% (leftarg = text, rightarg = text, function = public.trgm_match);
  end if;
end $$;
