-- Align the schema with the live repositories and the actual INDB GitHub workbook.
-- Idempotent on both a fresh install and databases that ran 001-003 before these fields existed.

alter table public.foods add column if not exists kcal_serving numeric(7,1);
alter table public.foods add column if not exists protein_serving numeric(6,2);
alter table public.foods add column if not exists carbs_serving numeric(6,2);
alter table public.foods add column if not exists fat_serving numeric(6,2);
alter table public.foods add column if not exists fibre_serving numeric(6,2);
alter table public.foods add column if not exists sugar_serving numeric(6,2);
alter table public.foods add column if not exists sodium_serving numeric(8,1);
alter table public.foods add column if not exists sfa_serving numeric(6,2);
alter table public.foods add column if not exists dataset_source text;
alter table public.foods add column if not exists source_url text;
alter table public.foods add column if not exists nutrients_per_100g jsonb not null default '{}';
alter table public.foods add column if not exists nutrients_per_serving jsonb not null default '{}';

create table if not exists public.food_ingredients (
  id bigint generated always as identity primary key,
  food_id bigint not null references public.foods(id) on delete cascade,
  ingredient text not null,
  ingredient_norm text not null check (length(ingredient_norm) > 0),
  source_food_code text,
  amount numeric(12,4),
  unit text,
  grams numeric(12,4),
  constraint food_ingredients_name_nonempty check (length(ingredient_norm) > 0)
);

do $$
begin
  if exists (select 1 from pg_constraint
             where conrelid = 'public.food_ingredients'::regclass
               and conname = 'food_ingredients_ingredient_norm_check')
     and not exists (select 1 from pg_constraint
                     where conrelid = 'public.food_ingredients'::regclass
                       and conname = 'food_ingredients_name_nonempty') then
    alter table public.food_ingredients
      rename constraint food_ingredients_ingredient_norm_check to food_ingredients_name_nonempty;
  end if;
  if not exists (select 1 from pg_constraint
                 where conrelid = 'public.food_ingredients'::regclass
                   and conname = 'food_ingredients_name_nonempty') then
    alter table public.food_ingredients
      add constraint food_ingredients_name_nonempty check (length(ingredient_norm) > 0);
  end if;
end $$;
create index if not exists food_ingredients_food on public.food_ingredients(food_id);
create index if not exists food_ingredients_name_trgm
  on public.food_ingredients using gin (ingredient_norm gin_trgm_ops);

alter table public.food_ingredients enable row level security;
drop policy if exists food_ingredients_read on public.food_ingredients;
create policy food_ingredients_read on public.food_ingredients for select using (true);

-- Enforce the same adult-only profile invariant for direct database writes as the API does.
alter table public.profiles drop constraint if exists profiles_birth_year_check;
alter table public.profiles add constraint profiles_birth_year_check
  check (birth_year is null or birth_year >= 1900);

create or replace function public.enforce_adult_profile_birth_year()
returns trigger
language plpgsql
set search_path = pg_catalog, public
as $$
begin
  if new.birth_year is not null
     and (new.birth_year < 1920 or new.birth_year > extract(year from current_date)::integer - 18) then
    raise exception using
      errcode = '23514',
      constraint = 'profiles_adult_birth_year',
      message = 'BiteMe.ai is for adults (18+).';
  end if;
  return new;
end;
$$;

drop trigger if exists profiles_adult_birth_year on public.profiles;
create trigger profiles_adult_birth_year
before insert or update of birth_year on public.profiles
for each row execute function public.enforce_adult_profile_birth_year();
