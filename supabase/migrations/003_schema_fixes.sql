-- BiteMe.ai: fixes for databases created from the original v2 001_core.sql /
-- 002_intake_habits_reminders.sql. Run 004_schema_alignment.sql after this file.
-- Idempotent: safe on fresh projects and on existing v2 databases.

-- INDB credit travels with every food row (ingest_indb.py / seed_demo_foods.py fill it).
alter table public.foods add column if not exists attribution text;

-- menu_scans.session_id points at the recommendation the scan produced.
do $$
begin
  if not exists (select 1 from pg_constraint where conname = 'menu_scans_session_fk') then
    alter table public.menu_scans add constraint menu_scans_session_fk
      foreign key (session_id) references public.reco_sessions(id) on delete set null;
  end if;
end $$;

-- Provenance values must match app.domain.models.Provenance.
do $$
declare t text;
begin
  foreach t in array array['menu_items','reco_items','meal_log_items'] loop
    if not exists (select 1 from pg_constraint where conname = t || '_provenance_check') then
      execute format('alter table public.%I add constraint %I check (provenance in '
                     '(''declared'',''indb'',''demo'',''estimate'',''user''))', t, t || '_provenance_check');
    end if;
  end loop;
end $$;

-- Indexes behind ON DELETE SET NULL / CASCADE foreign keys and the follow-up lookups.
create index if not exists meal_logs_reco_session on public.meal_logs(reco_session_id) where reco_session_id is not null;
create index if not exists meal_log_items_reco_item on public.meal_log_items(reco_item_id) where reco_item_id is not null;
create index if not exists reminders_reco_session on public.reminders(reco_session_id);
create index if not exists menu_items_food on public.menu_items(food_id) where food_id is not null;

-- Menu photos: same limits the API enforces (8 MB, images or PDF).
update storage.buckets
   set file_size_limit = 8388608,
       allowed_mime_types = array['image/jpeg','image/png','image/webp','image/heic','application/pdf']
 where id = 'menu-images';
