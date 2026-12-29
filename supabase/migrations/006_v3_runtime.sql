-- BiteMe.ai v3.1 — runtime: provenance expansion, durable AI tasks, task events, outbox,
-- action log (undo), conversation state, interaction log, user memory.
-- Requires 001-005. Run order: 006 -> 007 -> 008. Idempotent: safe to re-run.

-- ---------- 1. provenance & source vocabularies (must match app.domain.models.Provenance) ----------
-- New values: usda, web_published, derived.
do $$
declare t text;
begin
  foreach t in array array['menu_items','reco_items','meal_log_items'] loop
    execute format('alter table public.%I drop constraint if exists %I', t, t || '_provenance_check');
    execute format('alter table public.%I add constraint %I check (provenance in '
                   '(''declared'',''indb'',''usda'',''web_published'',''derived'',''demo'',''estimate'',''user''))',
                   t, t || '_provenance_check');
  end loop;
end $$;

alter table public.foods drop constraint if exists foods_source_check;
alter table public.foods add constraint foods_source_check
  check (source in ('indb','usda','web_published','derived','demo','estimate','user'));

-- Menu scan states for the Document AI pipeline (classify -> extract -> review -> resolve -> rank).
alter table public.menu_scans drop constraint if exists menu_scans_status_check;
alter table public.menu_scans add constraint menu_scans_status_check
  check (status in ('queued','classifying','reading','extracting','reviewing','matching','ranking',
                    'done','partially_done','failed'));

-- Assistant (text) turns can create logs too.
alter table public.meal_logs drop constraint if exists meal_logs_source_check;
alter table public.meal_logs add constraint meal_logs_source_check
  check (source in ('manual','voice','followup','reco','assistant'));

-- ---------- 2. durable AI tasks ----------
create table if not exists public.ai_tasks (
  id uuid primary key default gen_random_uuid(),
  user_id uuid references auth.users(id) on delete cascade,      -- null = system task (nightly precompute)
  kind text not null check (kind in ('menu_review','menu_rank','home_reco','resolve_dish','voice_turn',
                                     'assistant_turn','log_draft','followup_answer','precompute_picks',
                                     'nightly_resolve')),
  status text not null default 'queued'
    check (status in ('queued','running','waiting_user','succeeded','partially_succeeded','failed','cancelled')),
  input jsonb not null default '{}',
  cursor int not null default 0,
  result jsonb,
  error jsonb,
  idempotency_key text,
  parent_task_id uuid references public.ai_tasks(id) on delete set null,
  attempts int not null default 0,
  max_attempts int not null default 3,
  available_at timestamptz not null default now(),               -- backoff: not claimable before this
  lease_until timestamptz,
  locked_by text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  finished_at timestamptz,
  expires_at timestamptz not null default now() + interval '24 hours'
);
create unique index if not exists ai_tasks_idem on public.ai_tasks(idempotency_key) where idempotency_key is not null;
create index if not exists ai_tasks_claim on public.ai_tasks(available_at) where status in ('queued','running');
create index if not exists ai_tasks_user_active on public.ai_tasks(user_id, updated_at desc)
  where status in ('queued','running','waiting_user','failed');
create index if not exists ai_tasks_parent on public.ai_tasks(parent_task_id) where parent_task_id is not null;

create table if not exists public.ai_task_steps (
  task_id uuid not null references public.ai_tasks(id) on delete cascade,
  step_no int not null,
  user_id uuid references auth.users(id) on delete cascade,      -- denormalised for RLS
  name text not null,
  status text not null default 'pending'
    check (status in ('pending','running','succeeded','failed','skipped','waiting_user')),
  input_hash text,
  output jsonb,
  error jsonb,
  attempts int not null default 0,
  external_ref text,                                             -- e.g. Managed Agent session id, Doc AI job id
  started_at timestamptz,
  finished_at timestamptz,
  primary key (task_id, step_no)
);

-- Ordered event log per task: SSE replay with Last-Event-ID = seq.
create table if not exists public.ai_task_events (
  id bigint generated always as identity primary key,
  task_id uuid not null references public.ai_tasks(id) on delete cascade,
  user_id uuid references auth.users(id) on delete cascade,
  seq int not null,
  type text not null,
  data jsonb not null default '{}',
  created_at timestamptz not null default now(),
  unique (task_id, seq)
);

-- ---------- 3. outbox for side effects ----------
create table if not exists public.outbox (
  id bigint generated always as identity primary key,
  user_id uuid references auth.users(id) on delete cascade,
  task_id uuid references public.ai_tasks(id) on delete set null,
  kind text not null check (kind in ('push','agent_call','analytics','reminder_schedule','webhook')),
  payload jsonb not null,
  dedupe_key text unique,
  status text not null default 'pending' check (status in ('pending','sending','sent','failed','dead')),
  attempts int not null default 0,
  available_at timestamptz not null default now(),
  sent_at timestamptz,
  last_error text,
  created_at timestamptz not null default now()
);
create index if not exists outbox_due on public.outbox(available_at) where status = 'pending';

-- ---------- 4. action log (Action Registry; undo) ----------
create table if not exists public.action_log (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  action text not null,                                          -- registry name, e.g. 'confirm_log'
  risk text not null check (risk in ('read','reversible_write','confirm_write')),
  channel text not null check (channel in ('ui','voice','assistant','system')),
  args jsonb not null default '{}',
  result jsonb,
  idempotency_key text not null,
  undo_payload jsonb,                                            -- inverse operation; null = not undoable
  undo_expires_at timestamptz,
  undone_at timestamptz,
  task_id uuid references public.ai_tasks(id) on delete set null,
  created_at timestamptz not null default now(),
  unique (user_id, idempotency_key)
);
create index if not exists action_log_user on public.action_log(user_id, created_at desc);

-- ---------- 5. memory: working (conversation), episodic (interaction log), semantic (user_memory) ----------
create table if not exists public.conversation_state (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  channel text not null check (channel in ('voice','text')),
  language text not null default 'en-IN',
  working jsonb not null default '{}',                           -- referents, last cards, open drafts, pending clarify
  summary text,                                                  -- compacted older turns
  turn_count int not null default 0,
  last_turn_at timestamptz not null default now(),
  expires_at timestamptz not null default now() + interval '24 hours',
  created_at timestamptz not null default now()
);
create index if not exists conversation_state_user on public.conversation_state(user_id, last_turn_at desc);

create table if not exists public.interaction_log (
  id bigint generated always as identity primary key,
  user_id uuid not null references auth.users(id) on delete cascade,
  conversation_id uuid references public.conversation_state(id) on delete set null,
  task_id uuid references public.ai_tasks(id) on delete set null,
  role text not null check (role in ('user','assistant','tool','system')),
  kind text not null,                                            -- 'utterance','reply','tool_call','card_shown','choice'
  content jsonb not null default '{}',
  created_at timestamptz not null default now()
);
create index if not exists interaction_log_user on public.interaction_log(user_id, created_at desc);
create index if not exists interaction_log_conv on public.interaction_log(conversation_id, id);

create table if not exists public.user_memory (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  kind text not null check (kind in ('stated','inferred')),
  fact_key text not null,                                        -- e.g. 'dislike:mushroom', 'routine:late_dinner'
  value jsonb not null default '{}',
  text text not null,                                            -- human-readable, shown in "My profile"
  confidence numeric(3,2) not null default 1.0,
  source text not null,                                          -- 'voice','ui','habit_builder'
  evidence_ids uuid[] not null default '{}',
  status text not null default 'active' check (status in ('active','rejected','deleted')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create unique index if not exists user_memory_active_key on public.user_memory(user_id, fact_key) where status = 'active';

-- ---------- RLS: same pattern as 001/002 (own_read; API writes with service connection) ----------
do $$
declare t text;
begin
  foreach t in array array['ai_tasks','ai_task_steps','ai_task_events','action_log',
                           'conversation_state','interaction_log','user_memory'] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('drop policy if exists own_read on public.%I', t);
    execute format('create policy own_read on public.%I for select using (auth.uid() = user_id)', t);
  end loop;
end $$;
alter table public.outbox enable row level security;   -- service-only: no select policy
