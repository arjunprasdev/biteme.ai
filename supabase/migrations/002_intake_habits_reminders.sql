-- BiteMe.ai Drop 2: meal logging, today's intake, habit profile, durable follow-up reminders
create table if not exists public.meal_logs (
  id uuid primary key default uuid_generate_v4(),
  user_id uuid not null references auth.users(id) on delete cascade,
  eaten_at timestamptz not null default now(),
  local_date date not null,                 -- date in the user's timezone at eaten_at (denormalised for fast "today")
  slot text not null check (slot in ('breakfast','lunch','snack','dinner')),
  location text not null default 'home' check (location in ('restaurant','home','other')),
  source text not null check (source in ('manual','voice','followup','reco')),
  reco_session_id uuid references public.reco_sessions(id) on delete set null,
  reminder_id uuid,
  note text,
  created_at timestamptz not null default now(),
  deleted_at timestamptz
);
create index if not exists meal_logs_user_date on public.meal_logs(user_id, local_date) where deleted_at is null;

create table if not exists public.meal_log_items (
  id uuid primary key default uuid_generate_v4(),
  meal_log_id uuid not null references public.meal_logs(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  name text not null,
  food_id bigint references public.foods(id),
  reco_item_id uuid references public.reco_items(id) on delete set null,
  servings numeric(5,2) not null default 1,
  quantity_g numeric(7,1),
  nutrition jsonb not null,
  tags text[] not null default '{}',
  provenance text not null,
  confidence numeric(3,2) not null default 0.7
);
create index if not exists meal_log_items_log on public.meal_log_items(meal_log_id);

create table if not exists public.habit_profiles (
  user_id uuid primary key references auth.users(id) on delete cascade,
  stats jsonb not null default '{}',
  insights jsonb not null default '[]',
  version int not null default 1,
  computed_at timestamptz not null default now()
);

create table if not exists public.reminders (
  id uuid primary key default uuid_generate_v4(),
  user_id uuid not null references auth.users(id) on delete cascade,
  kind text not null check (kind in ('meal_followup','log_nudge')),
  reco_session_id uuid references public.reco_sessions(id) on delete cascade,
  due_at timestamptz not null,
  expires_at timestamptz not null,
  status text not null default 'scheduled'
    check (status in ('scheduled','sending','sent','answered','dismissed','expired','cancelled','failed')),
  attempts int not null default 0,
  channel text,                              -- 'push' | 'in_app'
  payload jsonb not null default '{}',
  sent_at timestamptz,
  answered_at timestamptz,
  last_error text,
  created_at timestamptz not null default now()
);
create index if not exists reminders_due on public.reminders(due_at) where status = 'scheduled';
create index if not exists reminders_user on public.reminders(user_id, status);

alter table public.meal_logs add constraint meal_logs_reminder_fk
  foreign key (reminder_id) references public.reminders(id) on delete set null;

do $$
declare t text;
begin
  foreach t in array array['meal_logs','meal_log_items','habit_profiles','reminders'] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('drop policy if exists own_read on public.%I', t);
    execute format('create policy own_read on public.%I for select using (auth.uid() = user_id)', t);
  end loop;
end $$;

-- Realtime: Today screen refreshes when a log lands from another device / the follow-up flow
alter publication supabase_realtime add table public.meal_logs;
alter publication supabase_realtime add table public.reminders;

-- OPTIONAL (multi-instance / serverless hosting): let Postgres trigger dispatch every minute.
-- Requires pg_cron + pg_net enabled in Supabase. Replace URL and secret.
-- select cron.schedule('biteme-dispatch', '* * * * *', $$
--   select net.http_post(url := 'https://YOUR-API/internal/dispatch',
--                        headers := jsonb_build_object('x-cron-secret', 'YOUR_CRON_SECRET'))
-- $$);
