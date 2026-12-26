-- BiteMe.ai — 001_biteme_init.sql  (schema from ARCHITECTURE.md + Drop 1 additions)
-- Run once in Supabase: SQL Editor -> New query -> paste -> Run.

create extension if not exists pg_trgm;
create extension if not exists pgcrypto;

-- ============ USER ============
create table public.profiles (
  id uuid primary key references auth.users(id) on delete cascade,
  display_name text,
  language_code text not null default 'en-IN',
  timezone text not null default 'Asia/Kolkata',
  diet text not null default 'any' check (diet in ('any','veg','nonveg','vegan','jain','eggetarian')),
  allergies text[] not null default '{}',
  dislikes text[] not null default '{}',
  sex text check (sex in ('male','female','other')),
  birth_year int check (birth_year between 1900 and 2008),
  height_cm numeric(5,1), weight_kg numeric(5,1),
  activity_level text default 'light' check (activity_level in ('sedentary','light','moderate','active','very_active')),
  onboarded_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.consents (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(id) on delete cascade,
  kind text not null check (kind in ('meal_history','voice_transcripts','push','analytics')),
  granted boolean not null,
  created_at timestamptz not null default now()
);

create table public.goals (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(id) on delete cascade,
  type text not null check (type in ('weight_loss','muscle_gain','maintain','diabetes_aware','high_protein')),
  target_kcal int not null check (target_kcal between 1000 and 5000),
  target_protein_g int not null, target_carbs_g int not null,
  target_fat_g int not null, target_fiber_g int not null default 30,
  status text not null default 'active' check (status in ('active','paused','completed')),
  start_date date not null default current_date, end_date date,
  created_at timestamptz not null default now()
);
create unique index goals_one_active on public.goals(user_id) where status = 'active';

-- ============ KNOWLEDGE BASE ============
create table public.foods (
  id uuid primary key default gen_random_uuid(),
  source text not null check (source in ('indb','user','curated','demo_seed')),
  source_code text,
  name text not null,
  category text, cuisine text, region text, state text,
  veg boolean,
  serving_desc text, serving_g numeric(7,1),
  kcal_100g numeric(7,1), protein_100g numeric(6,2), carbs_100g numeric(6,2),
  fat_100g numeric(6,2), fiber_100g numeric(6,2), sodium_mg_100g numeric(8,1),
  kcal_serving numeric(7,1), protein_serving numeric(6,2), carbs_serving numeric(6,2),
  fat_serving numeric(6,2), fiber_serving numeric(6,2),
  cooking_method text,
  attribution text not null,
  created_at timestamptz not null default now(),
  unique (source, source_code)
);

create table public.food_ingredients (
  food_id uuid not null references public.foods(id) on delete cascade,
  ingredient text not null,
  grams numeric(7,1),
  primary key (food_id, ingredient)
);

create table public.food_aliases (
  id uuid primary key default gen_random_uuid(),
  food_id uuid not null references public.foods(id) on delete cascade,
  alias text not null,
  alias_norm text not null,
  language_code text not null,
  script text,
  kind text not null check (kind in ('original','translated','transliterated','user','menu')),
  verified boolean not null default false
);
create index food_aliases_norm_exact on public.food_aliases(alias_norm);
create index food_aliases_norm_trgm on public.food_aliases using gin (alias_norm gin_trgm_ops);

create table public.match_cache (
  name_norm text primary key,
  food_id uuid references public.foods(id) on delete set null,
  probability numeric(4,3),
  estimate jsonb,
  updated_at timestamptz not null default now()
);

-- ============ MENU SCANS ============
create table public.menu_scans (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(id) on delete cascade,
  channel text not null check (channel in ('ui','voice')),
  voice_session_id uuid,
  restaurant_name text,
  language_hint text,
  status text not null default 'created' check (status in
    ('created','uploading','queued','ocr_running','structuring','matching','ranking',
     'completed','partially_completed','failed','cancelled')),
  progress int not null default 0 check (progress between 0 and 100),
  error text,
  recommendation_session_id uuid,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  completed_at timestamptz
);

create table public.menu_scan_images (
  id uuid primary key default gen_random_uuid(),
  scan_id uuid not null references public.menu_scans(id) on delete cascade,
  page_no int not null,
  storage_path text not null,
  sha256 text not null,
  language_hint text,
  ocr_status text not null default 'pending' check (ocr_status in ('pending','running','done','failed','cached')),
  ocr_text text,
  docai_job_id text,
  error text,
  unique (scan_id, page_no)
);
create index menu_scan_images_sha on public.menu_scan_images(sha256);

create table public.menu_items (
  id uuid primary key default gen_random_uuid(),
  scan_id uuid not null references public.menu_scans(id) on delete cascade,
  page_no int,
  section text,
  name_raw text not null, name_en text, name_norm text not null,
  description text, price text,
  declared_kcal int, declared_serving text,
  veg boolean, cooking_method text,
  matched_food_id uuid references public.foods(id),
  match_probability numeric(4,3),
  nutrition jsonb not null,
  created_at timestamptz not null default now()
);

-- ============ RECOMMENDATIONS ============
create table public.recommendation_sessions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(id) on delete cascade,
  kind text not null check (kind in ('restaurant','home')),
  channel text not null check (channel in ('ui','voice')),
  menu_scan_id uuid references public.menu_scans(id) on delete set null,
  request jsonb,
  context_snapshot jsonb not null,
  meal_slot text not null,
  relative_best boolean not null default false,
  created_at timestamptz not null default now()
);
alter table public.menu_scans add constraint menu_scans_reco_fk
  foreign key (recommendation_session_id) references public.recommendation_sessions(id) on delete set null;

create table public.recommendation_items (
  id uuid primary key default gen_random_uuid(),
  session_id uuid not null references public.recommendation_sessions(id) on delete cascade,
  menu_item_id uuid references public.menu_items(id) on delete set null,
  food_id uuid references public.foods(id),
  name text not null,
  bucket text not null check (bucket in ('best','better','good','others','excluded')),
  rank int not null,
  score numeric(4,3) not null,
  score_breakdown jsonb not null,
  nutrition jsonb not null,
  adjustments text[] not null default '{}',
  reason text,
  excluded_reason text
);
create index reco_items_session on public.recommendation_items(session_id, bucket, rank);

-- ============ MEALS / INTAKE ============
create table public.meal_logs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(id) on delete cascade,
  eaten_at timestamptz not null,
  meal_slot text not null check (meal_slot in ('breakfast','lunch','snack','dinner')),
  location_type text not null default 'other' check (location_type in ('restaurant','home','other')),
  source text not null check (source in ('manual','voice','followup','restaurant_scan','home_reco')),
  recommendation_session_id uuid references public.recommendation_sessions(id) on delete set null,
  notes text,
  created_at timestamptz not null default now()
);
create index meal_logs_user_time on public.meal_logs(user_id, eaten_at desc);

create table public.meal_log_items (
  id uuid primary key default gen_random_uuid(),
  meal_log_id uuid not null references public.meal_logs(id) on delete cascade,
  food_id uuid references public.foods(id),
  recommendation_item_id uuid references public.recommendation_items(id) on delete set null,
  name text not null,
  portion numeric(4,2) not null default 1 check (portion > 0 and portion <= 10),
  kcal numeric(7,1) not null, protein_g numeric(6,1), carbs_g numeric(6,1),
  fat_g numeric(6,1), fiber_g numeric(6,1),
  tier text not null check (tier in ('declared','reference','estimated','user'))
);

create view public.daily_intake with (security_invoker = true) as
select l.user_id,
       (l.eaten_at at time zone p.timezone)::date as day,
       sum(i.kcal) as kcal, sum(i.protein_g) as protein_g, sum(i.carbs_g) as carbs_g,
       sum(i.fat_g) as fat_g, sum(i.fiber_g) as fiber_g, count(distinct l.id) as meals
from public.meal_logs l
join public.meal_log_items i on i.meal_log_id = l.id
join public.profiles p on p.id = l.user_id
group by l.user_id, (l.eaten_at at time zone p.timezone)::date;

-- ============ HABITS ============
create table public.habit_events (
  id bigint generated always as identity primary key,
  user_id uuid not null references public.profiles(id) on delete cascade,
  type text not null check (type in ('meal_logged','meal_edited','meal_deleted','reco_shown','reco_chosen',
        'followup_answered','followup_ignored','goal_changed','voice_turn','scan_completed')),
  payload jsonb not null default '{}',
  created_at timestamptz not null default now()
);
create index habit_events_user_time on public.habit_events(user_id, created_at desc);

create table public.habit_profiles (
  user_id uuid primary key references public.profiles(id) on delete cascade,
  stats jsonb not null,
  version int not null default 1,
  dirty boolean not null default false,
  computed_at timestamptz not null default now()
);

create table public.habit_insights (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(id) on delete cascade,
  period_start date not null, period_end date not null,
  language_code text not null,
  insights jsonb not null,
  created_at timestamptz not null default now()
);

-- ============ REMINDERS / PUSH ============
create table public.reminders (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(id) on delete cascade,
  kind text not null check (kind in ('meal_followup','log_nudge')),
  recommendation_session_id uuid references public.recommendation_sessions(id) on delete cascade,
  due_at timestamptz not null,
  expires_at timestamptz not null,
  status text not null default 'scheduled' check (status in ('scheduled','sent','answered','cancelled','expired')),
  channels_sent text[] not null default '{}',
  payload jsonb not null default '{}',
  sent_at timestamptz, answered_at timestamptz,
  created_at timestamptz not null default now()
);
create index reminders_due on public.reminders(status, due_at);
create unique index reminders_one_followup on public.reminders(recommendation_session_id) where kind = 'meal_followup';

create table public.push_subscriptions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(id) on delete cascade,
  endpoint text not null unique, p256dh text not null, auth text not null,
  user_agent text,
  created_at timestamptz not null default now()
);

-- ============ VOICE ============
create table public.voice_sessions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(id) on delete cascade,
  language_code text,
  state text not null default 'IDLE',
  recommendation_session_id uuid references public.recommendation_sessions(id) on delete set null,
  history jsonb not null default '[]',
  updated_at timestamptz not null default now()
);

-- ============ RLS ============
do $$
declare t text;
begin
  foreach t in array array['consents','goals','menu_scans','recommendation_sessions','meal_logs',
                           'habit_events','habit_profiles','habit_insights','reminders',
                           'push_subscriptions','voice_sessions']
  loop
    execute format('alter table public.%I enable row level security', t);
    execute format('create policy own_rows on public.%I for all using (auth.uid() = user_id) with check (auth.uid() = user_id)', t);
  end loop;
end $$;

alter table public.profiles enable row level security;
create policy own_profile on public.profiles for all using (auth.uid() = id) with check (auth.uid() = id);

alter table public.menu_scan_images enable row level security;
create policy own_scan_images on public.menu_scan_images for select
  using (exists (select 1 from public.menu_scans s where s.id = scan_id and s.user_id = auth.uid()));
alter table public.menu_items enable row level security;
create policy own_menu_items on public.menu_items for select
  using (exists (select 1 from public.menu_scans s where s.id = scan_id and s.user_id = auth.uid()));
alter table public.recommendation_items enable row level security;
create policy own_reco_items on public.recommendation_items for select
  using (exists (select 1 from public.recommendation_sessions r where r.id = session_id and r.user_id = auth.uid()));
alter table public.meal_log_items enable row level security;
create policy own_meal_items on public.meal_log_items for select
  using (exists (select 1 from public.meal_logs m where m.id = meal_log_id and m.user_id = auth.uid()));

alter table public.foods enable row level security;
create policy read_foods on public.foods for select to authenticated using (true);
alter table public.food_ingredients enable row level security;
create policy read_food_ingredients on public.food_ingredients for select to authenticated using (true);
alter table public.food_aliases enable row level security;
create policy read_food_aliases on public.food_aliases for select to authenticated using (true);
alter table public.match_cache enable row level security;  -- backend (service role) only

-- Realtime: the app subscribes to its own scan progress
alter publication supabase_realtime add table public.menu_scans;

-- Private storage bucket for menu photos: users can only touch {their uid}/...
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('menu-images', 'menu-images', false, 8388608, array['image/jpeg','image/png','image/webp'])
on conflict (id) do nothing;
create policy menu_images_own on storage.objects for all to authenticated
  using (bucket_id = 'menu-images' and (storage.foldername(name))[1] = auth.uid()::text)
  with check (bucket_id = 'menu-images' and (storage.foldername(name))[1] = auth.uid()::text);
