-- BiteMe.ai core schema: profile, goals, foods, menu scans, recommendations, push, habit events.
-- Fresh project: run 001_core.sql -> 002_intake_habits_reminders.sql -> 003_schema_fixes.sql
-- -> 004_schema_alignment.sql.
-- Every statement is idempotent, so re-running a file is safe.
create extension if not exists pg_trgm;

-- The pre-v2 schema (old 001_biteme_init.sql) used profiles.id / recommendation_sessions / uuid food ids.
-- `create table if not exists` would silently keep that shape and the API would fail at runtime, so stop here.
do $$
begin
  if exists (select 1 from information_schema.tables where table_schema = 'public' and table_name = 'profiles')
     and not exists (select 1 from information_schema.columns
                     where table_schema = 'public' and table_name = 'profiles' and column_name = 'user_id') then
    raise exception 'Legacy BiteMe schema detected (public.profiles has no user_id). Drop the old tables first - see README "Database".';
  end if;
end $$;

-- ---------- profile & goals ----------
create table if not exists public.profiles (
  user_id uuid primary key references auth.users(id) on delete cascade,
  display_name text,
  sex text check (sex in ('female','male','other')),
  birth_year int check (birth_year >= 1900),
  height_cm numeric(5,1) check (height_cm between 90 and 250),
  weight_kg numeric(5,1) check (weight_kg between 25 and 300),
  activity_level text not null default 'light' check (activity_level in ('sedentary','light','moderate','active')),
  diet_pref text not null default 'veg' check (diet_pref in ('veg','eggetarian','nonveg','vegan','jain')),
  allergies text[] not null default '{}',
  conditions text[] not null default '{}',
  region_state text,
  preferred_language text not null default 'en-IN',
  timezone text not null default 'Asia/Kolkata',
  quiet_start time not null default '22:00',
  quiet_end time not null default '07:30',
  onboarded_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.goals (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  type text not null check (type in ('lose_weight','gain_muscle','maintain','manage_diabetes','heart_health','eat_balanced')),
  targets jsonb not null,
  active boolean not null default true,
  started_at timestamptz not null default now(),
  ended_at timestamptz
);
create unique index if not exists goals_one_active on public.goals(user_id) where active;

-- ---------- nutrition reference ----------
create table if not exists public.foods (
  id bigserial primary key,
  source text not null check (source in ('indb','demo','estimate')),
  source_code text,
  name text not null,
  name_norm text not null,
  aliases text[] not null default '{}',
  category text,
  region_states text[] not null default '{}',
  diet text check (diet in ('veg','eggetarian','nonveg','vegan','jain')),
  tags text[] not null default '{}',
  serving_g numeric(7,1),
  serving_desc text,
  kcal_100 numeric(7,1), protein_100 numeric(6,2), carbs_100 numeric(6,2), fat_100 numeric(6,2),
  fibre_100 numeric(6,2), sugar_100 numeric(6,2), sodium_100 numeric(8,1), sfa_100 numeric(6,2),
  kcal_serving numeric(7,1), protein_serving numeric(6,2), carbs_serving numeric(6,2),
  fat_serving numeric(6,2), fibre_serving numeric(6,2), sugar_serving numeric(6,2),
  sodium_serving numeric(8,1), sfa_serving numeric(6,2),
  dataset_source text,
  source_url text,
  nutrients_per_100g jsonb not null default '{}',
  nutrients_per_serving jsonb not null default '{}',
  attribution text,
  created_at timestamptz not null default now(),
  unique (source, source_code)
);
create index if not exists foods_name_trgm on public.foods using gin (name_norm gin_trgm_ops);
create index if not exists foods_aliases_gin on public.foods using gin (aliases);
create index if not exists foods_category on public.foods(category);

-- Ingredient rows come from the real INDB recipes.xlsx workbook. Keeping these separate
-- lets home-meal suggestions search recipe ingredients instead of only dish names.
create table if not exists public.food_ingredients (
  id bigint generated always as identity primary key,
  food_id bigint not null references public.foods(id) on delete cascade,
  ingredient text not null,
  ingredient_norm text not null,
  source_food_code text,
  amount numeric(12,4),
  unit text,
  grams numeric(12,4),
  constraint food_ingredients_name_nonempty check (length(ingredient_norm) > 0)
);
create index if not exists food_ingredients_food on public.food_ingredients(food_id);
create index if not exists food_ingredients_name_trgm on public.food_ingredients using gin (ingredient_norm gin_trgm_ops);

-- ---------- menu scans ----------
create table if not exists public.menu_scans (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  status text not null default 'queued' check (status in ('queued','reading','matching','ranking','done','failed')),
  image_paths text[] not null default '{}',
  raw_text text,
  restaurant_name text,
  slot text,
  error text,
  session_id uuid,               -- -> reco_sessions(id), FK added below once that table exists
  created_at timestamptz not null default now(),
  completed_at timestamptz
);
create index if not exists menu_scans_user on public.menu_scans(user_id, created_at desc);

create table if not exists public.menu_items (
  id uuid primary key default gen_random_uuid(),
  scan_id uuid not null references public.menu_scans(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  name text not null,
  section text,
  price numeric(9,2),
  description text,
  declared jsonb,
  food_id bigint references public.foods(id),
  match_score numeric(4,3),
  nutrition jsonb,
  provenance text check (provenance in ('declared','indb','demo','estimate','user'))
);
create index if not exists menu_items_scan on public.menu_items(scan_id);

-- ---------- recommendations ----------
create table if not exists public.reco_sessions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  kind text not null check (kind in ('restaurant','home')),
  scan_id uuid references public.menu_scans(id) on delete set null,
  slot text,
  input jsonb not null default '{}',
  context_snapshot jsonb not null default '{}',
  envelope jsonb,
  language text not null default 'en-IN',
  created_at timestamptz not null default now()
);
create index if not exists reco_sessions_user on public.reco_sessions(user_id, created_at desc);

create table if not exists public.reco_items (
  id uuid primary key default gen_random_uuid(),
  session_id uuid not null references public.reco_sessions(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  tier text not null check (tier in ('best','better','good')),
  rank int not null,
  name text not null,
  food_id bigint references public.foods(id),
  menu_item_id uuid references public.menu_items(id) on delete set null,
  nutrition jsonb not null,
  provenance text not null check (provenance in ('declared','indb','demo','estimate','user')),
  confidence numeric(3,2) not null default 0.7,
  serving_desc text,
  reasons text[] not null default '{}',
  tweaks text[] not null default '{}',
  score numeric(8,3)
);
create index if not exists reco_items_session on public.reco_items(session_id, tier, rank);

do $$
begin
  if not exists (select 1 from pg_constraint where conname = 'menu_scans_session_fk') then
    alter table public.menu_scans add constraint menu_scans_session_fk
      foreign key (session_id) references public.reco_sessions(id) on delete set null;
  end if;
end $$;

-- ---------- push & voice ----------
create table if not exists public.push_subscriptions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  endpoint text not null unique,
  p256dh text not null,
  auth text not null,
  user_agent text,
  created_at timestamptz not null default now(),
  last_success_at timestamptz,
  failed_count int not null default 0
);
create index if not exists push_subs_user on public.push_subscriptions(user_id);

create table if not exists public.habit_events (
  id bigserial primary key,
  user_id uuid not null references auth.users(id) on delete cascade,
  type text not null,
  payload jsonb not null default '{}',
  created_at timestamptz not null default now()
);
create index if not exists habit_events_user on public.habit_events(user_id, created_at desc);

-- ---------- RLS: users may read their own rows; the API writes with the service connection ----------
do $$
declare t text;
begin
  foreach t in array array['profiles','goals','menu_scans','menu_items','reco_sessions','reco_items',
                           'push_subscriptions','habit_events'] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('drop policy if exists own_read on public.%I', t);
    execute format('create policy own_read on public.%I for select using (auth.uid() = user_id)', t);
  end loop;
end $$;
alter table public.foods enable row level security;
drop policy if exists foods_read on public.foods;
create policy foods_read on public.foods for select using (true);
alter table public.food_ingredients enable row level security;
drop policy if exists food_ingredients_read on public.food_ingredients;
create policy food_ingredients_read on public.food_ingredients for select using (true);

-- private bucket for menu photos
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('menu-images', 'menu-images', false, 8388608, array['image/jpeg','image/png','image/webp','image/heic','application/pdf'])
on conflict (id) do nothing;
