-- BiteMe.ai v3.1 — 012: B9 hardening (rate limits, per-tool usage/cost, retention indexes). Requires 006–011.
-- Idempotent: safe to apply twice. Both new tables are service-only (RLS on, no policy).

-- ---------- per-user fixed-window rate-limit counters (AI routes) ----------
-- One row per (user, bucket, window size, window start). The API upserts and reads the count in one statement.
create table if not exists public.rate_limit_counters (
  user_id uuid not null references auth.users(id) on delete cascade,
  bucket text not null,                            -- 'assistant' | 'ai_action' | 'menu_scan' | 'voice_session' | 'voice_turn'
  window_secs int not null,
  window_start timestamptz not null,
  count int not null default 0,
  primary key (user_id, bucket, window_secs, window_start)
);
create index if not exists rate_limit_counters_window on public.rate_limit_counters(window_start);

-- ---------- model / provider usage, attributed to task, step and tool ----------
-- Written asynchronously by app/core/usage.py (telemetry: a lost row never affects the user path).
-- cost is NULL unless a price for (provider, model) is configured (data/pricing_v1.json or BITEME_PRICING_FILE).
create table if not exists public.ai_usage (
  id bigint generated always as identity primary key,
  created_at timestamptz not null default now(),
  user_id uuid references auth.users(id) on delete cascade,      -- null = system work (research, nightly)
  task_id uuid,                                                  -- no FK: tasks are purged after 24 h, usage is kept longer
  task_kind text,
  step_no int,
  step_name text,
  tool text,                                                     -- assistant tool / action, else the step name or a voice stage
  provider text not null,                                        -- resilience policy name, e.g. 'sarvam_chat'
  model text,
  operation text not null,                                       -- 'chat' | 'translate' | 'tts' | 'stt' | 'extract' | ...
  input_tokens int,
  output_tokens int,
  units numeric,                                                 -- billable quantity in `unit` (tokens are in the two columns)
  unit text,                                                     -- 'calls' | 'chars' | 'audio_seconds' | 'pages' | 'texts'
  latency_ms numeric,
  ok boolean not null default true,
  cost numeric,
  currency text
);
create index if not exists ai_usage_created on public.ai_usage(created_at);
create index if not exists ai_usage_task on public.ai_usage(task_id) where task_id is not null;

-- ---------- retention support ----------
create index if not exists ai_task_events_created on public.ai_task_events(created_at);
create index if not exists conversation_state_expires on public.conversation_state(expires_at);

alter table public.rate_limit_counters enable row level security;   -- service-only: no policy
alter table public.ai_usage enable row level security;              -- service-only: no policy
