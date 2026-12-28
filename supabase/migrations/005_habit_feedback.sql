-- Preferences survive recomputation of stats and insights.
alter table public.habit_profiles add column if not exists feedback jsonb not null default '{}';

-- Optional user-declared preferences; established profiles retain their old behaviour.
alter table public.profiles add column if not exists avoided_foods text[] not null default '{}';
alter table public.profiles add column if not exists cuisines text[] not null default '{}';
alter table public.profiles add column if not exists meal_times jsonb not null default '{}';
alter table public.profiles add column if not exists history_consent boolean;
