-- BiteMe.ai B6 — Nutrition research agent: who waits for an upgraded value, and an audit of every record the
-- agent submitted (accepted or rejected, with reasons). Requires 006-010. Idempotent.

-- Cards that showed a provisional value register here; when the research task upgrades the resolution, a
-- `value.upgraded` event is appended to every watching task (the user's own task stream).
create table if not exists public.resolution_watchers (
  resolution_id bigint not null references public.nutrition_resolutions(id) on delete cascade,
  task_id uuid not null references public.ai_tasks(id) on delete cascade,
  user_id uuid references auth.users(id) on delete cascade,
  created_at timestamptz not null default now(),
  notified_at timestamptz,
  primary key (resolution_id, task_id)
);
create index if not exists resolution_watchers_task on public.resolution_watchers(task_id);
create index if not exists nutrition_resolutions_upgrade_task on public.nutrition_resolutions(upgrade_task_id)
  where upgrade_task_id is not null;

-- Every submit_food_record call from the hosted agent. Holds no user identifiers (jobs carry only dish,
-- portion and region_key). Rejected records stay here with their reasons (verifier audit + eval input).
create table if not exists public.research_submissions (
  id bigint generated always as identity primary key,
  task_id uuid references public.ai_tasks(id) on delete set null,
  dish text not null,
  dish_norm text not null,
  region_key text,
  kind text not null check (kind in ('derived','web_published')),
  outcome text not null check (outcome in ('accepted','rejected')),
  reasons jsonb not null default '[]',
  record jsonb not null,                           -- merged recipe / verified panel + cited sources (no numbers from the model)
  food_id bigint references public.foods(id) on delete set null,
  product_id bigint references public.products(id) on delete set null,
  agent_version text,
  created_at timestamptz not null default now()
);
create index if not exists research_submissions_dish on public.research_submissions(dish_norm, created_at desc);

do $$
begin
  alter table public.resolution_watchers enable row level security;
  drop policy if exists own_read on public.resolution_watchers;
  create policy own_read on public.resolution_watchers for select using (auth.uid() = user_id);
end $$;
alter table public.research_submissions enable row level security;   -- service-only: no policy
