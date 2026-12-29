-- BiteMe.ai v3.1 — location, meal context, context preferences, precomputed home picks, eval runs.
-- Requires 006, 007. Idempotent.

-- ---------- location ----------
alter table public.profiles add column if not exists location_consent text
  check (location_consent in ('gps','ip_only','none'));
alter table public.profiles add column if not exists home_city text;
alter table public.profiles add column if not exists home_country text not null default 'IN';
alter table public.profiles add column if not exists voice_id text;              -- Bulbul speaker / Content Studio voice

create table if not exists public.user_locations (
  user_id uuid primary key references auth.users(id) on delete cascade,
  city text,
  state text,
  country text,
  region_key text not null,                        -- 'IN-KA-Bengaluru' | 'US-CA' | 'IN'
  lat_round numeric(6,2),                          -- ~1 km precision only; never store raw GPS
  lon_round numeric(6,2),
  source text not null check (source in ('gps','ip','profile')),
  updated_at timestamptz not null default now()
);

-- ---------- meal context (captured at log time; feeds Habit Garden context preferences) ----------
alter table public.meal_logs add column if not exists daypart text
  check (daypart in ('early_morning','morning','midday','afternoon','evening','late_night'));
alter table public.meal_logs add column if not exists day_type text check (day_type in ('weekday','weekend','festival'));
alter table public.meal_logs add column if not exists season text check (season in ('summer','monsoon','post_monsoon','winter'));
alter table public.meal_logs add column if not exists place_region_key text;
alter table public.meal_logs add column if not exists is_travel boolean not null default false;
alter table public.meal_logs add column if not exists channel text check (channel in ('cooked','ordered','eat_out','packaged'));
alter table public.meal_logs add column if not exists company text check (company in ('alone','family','friends','guests','colleagues'));
alter table public.meal_logs add column if not exists occasion text;
alter table public.meal_logs add column if not exists action_id uuid references public.action_log(id) on delete set null;

create table if not exists public.preference_stats (
  user_id uuid not null references auth.users(id) on delete cascade,
  context_key text not null,                       -- 'daypart=late_night', 'season=monsoon', 'company=guests'
  subject_type text not null check (subject_type in ('family','food')),
  subject text not null,                           -- family name or foods.id as text
  count int not null,
  smoothed_score numeric(6,4) not null,
  evidence_ids uuid[] not null default '{}',       -- meal_logs ids
  computed_at timestamptz not null default now(),
  primary key (user_id, context_key, subject_type, subject)
);

-- ---------- precomputed Home picks (replaces process-local preview cache) ----------
create table if not exists public.home_picks_cache (
  user_id uuid not null references auth.users(id) on delete cascade,
  local_date date not null,
  slot text not null check (slot in ('breakfast','lunch','snack','dinner')),
  context_hash text not null,                      -- goal + intake + location + rules version
  picks jsonb not null,
  computed_at timestamptz not null default now(),
  expires_at timestamptz not null,
  primary key (user_id, local_date, slot)
);

-- ---------- evaluation harness results (service-only) ----------
create table if not exists public.eval_runs (
  id uuid primary key default gen_random_uuid(),
  suite text not null,                             -- 'nutrition_accuracy','reco_rules','router','voice'
  model text,
  prompt_version text,
  agent_version text,
  metrics jsonb not null,
  passed boolean not null,
  notes text,
  created_at timestamptz not null default now()
);

do $$
declare t text;
begin
  foreach t in array array['user_locations','preference_stats','home_picks_cache'] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('drop policy if exists own_read on public.%I', t);
    execute format('create policy own_read on public.%I for select using (auth.uid() = user_id)', t);
  end loop;
end $$;
alter table public.eval_runs enable row level security;

-- Realtime: Today and cards can react to task completion from another device (optional).
do $$
begin
  if exists (select 1 from pg_publication where pubname = 'supabase_realtime')
     and not exists (select 1 from pg_publication_tables
                     where pubname = 'supabase_realtime' and schemaname = 'public' and tablename = 'ai_tasks') then
    alter publication supabase_realtime add table public.ai_tasks;
  end if;
end $$;
