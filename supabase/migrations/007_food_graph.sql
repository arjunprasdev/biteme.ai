-- BiteMe.ai v3.1 — food knowledge graph: sources, ingredients, recipes, products, resolutions,
-- embeddings, trusted domains, nutrition rules. Requires 006. Idempotent.
-- Design: public.foods stays the DISH table (v1 code keeps working). food_ingredients stays the raw
-- INDB recipe-line table. New normalised layers sit beside them.
create extension if not exists vector;

-- ---------- sources (datasets and individual web pages) ----------
create table if not exists public.nutrient_sources (
  id bigint generated always as identity primary key,
  kind text not null check (kind in ('dataset','web_page','menu','brand_label','user')),
  code text unique,                       -- datasets: 'indb','indb_us_fct','indb_uk_fct','indb_usda_nrf','ifct',
                                          -- 'usda_foundation','usda_sr_legacy','usda_fndds','usda_branded'
  publisher text,
  title text,
  url text,
  licence text,
  licence_status text not null default 'pending' check (licence_status in ('verified','pending','restricted')),
  attribution text,                       -- exact credit line shown in UI
  region_key text,                        -- e.g. 'IN-KA-Bengaluru' for a café page
  retrieved_at timestamptz not null default now()
);
-- One row per web page (agent citations are deduped by URL). Datasets are keyed by `code` and may share a
-- landing URL (all USDA FoodData Central data types), so the URL index covers web pages only.
drop index if exists public.nutrient_sources_url;
create unique index if not exists nutrient_sources_web_url on public.nutrient_sources(url)
  where kind = 'web_page' and url is not null;

-- ---------- dish table (foods) extensions ----------
alter table public.foods add column if not exists role text
  check (role in ('main','carb_base','side','accompaniment','beverage','dessert','snack','ingredient','condiment'));
alter table public.foods add column if not exists cuisine text;
alter table public.foods add column if not exists family text;                 -- e.g. 'noodles','dal','biryani'
alter table public.foods add column if not exists course text;
alter table public.foods add column if not exists seasons text[] not null default '{}';
alter table public.foods add column if not exists source_id bigint references public.nutrient_sources(id);
alter table public.foods add column if not exists confidence numeric(3,2);
alter table public.foods add column if not exists version int not null default 1;
alter table public.foods add column if not exists updated_at timestamptz not null default now();
create index if not exists foods_family on public.foods(family) where family is not null;
create index if not exists foods_role on public.foods(role) where role is not null;

-- ---------- ingredients ----------
create table if not exists public.ingredients (
  id bigint generated always as identity primary key,
  canonical_name text not null,
  name_norm text not null unique,
  aliases text[] not null default '{}',
  food_group text,
  allergen_classes text[] not null default '{}',   -- 'milk','peanut','tree_nut','gluten','soy','egg','fish','shellfish','sesame','mustard'
  diet_flags text[] not null default '{}',         -- 'veg','vegan','jain_ok','egg','meat','fish'
  created_at timestamptz not null default now()
);
create index if not exists ingredients_name_trgm on public.ingredients using gin (name_norm gin_trgm_ops);
create index if not exists ingredients_aliases on public.ingredients using gin (aliases);

create table if not exists public.ingredient_nutrients (
  id bigint generated always as identity primary key,
  ingredient_id bigint not null references public.ingredients(id) on delete cascade,
  source_id bigint not null references public.nutrient_sources(id),
  source_code text,                                -- code inside the dataset (INDB food code, FDC id)
  per_100g jsonb not null,                         -- keys: kcal, protein_g, carbs_g, fat_g, fibre_g, sugar_g, sodium_mg, sfa_g
  retention_profile text,                          -- key into INDB USDA_nrf retention factors
  unique (ingredient_id, source_id)
);

-- Link raw INDB recipe lines to normalised ingredients (filled by the ingest mapper).
alter table public.food_ingredients add column if not exists ingredient_id bigint references public.ingredients(id);
create index if not exists food_ingredients_ingredient on public.food_ingredients(ingredient_id) where ingredient_id is not null;

-- ---------- recipes (versioned; INDB, FNDDS, derived by the Nutrition agent, user) ----------
create table if not exists public.recipes (
  id bigint generated always as identity primary key,
  food_id bigint not null references public.foods(id) on delete cascade,
  origin text not null check (origin in ('indb','fndds','derived','user')),
  servings numeric(6,2) not null default 1,
  serving_g numeric(7,1),
  cooked_weight_g numeric(8,1),
  method_tags text[] not null default '{}',
  confidence numeric(3,2) not null default 0.7,
  version int not null default 1,
  status text not null default 'active' check (status in ('active','superseded','rejected')),
  source_ids bigint[] not null default '{}',
  created_by_task uuid references public.ai_tasks(id) on delete set null,
  created_at timestamptz not null default now()
);
create unique index if not exists recipes_one_active on public.recipes(food_id, origin) where status = 'active';

create table if not exists public.recipe_ingredients (
  id bigint generated always as identity primary key,
  recipe_id bigint not null references public.recipes(id) on delete cascade,
  ingredient_id bigint not null references public.ingredients(id),
  raw_name text not null,                          -- name as drafted / as in INDB (shown to users)
  grams_raw numeric(9,2) not null check (grams_raw >= 0),
  mapping_confidence numeric(3,2) not null default 1.0,
  food_ingredient_id bigint references public.food_ingredients(id) on delete set null
);
create index if not exists recipe_ingredients_recipe on public.recipe_ingredients(recipe_id);

-- ---------- packaged / branded / chain products ----------
create table if not exists public.products (
  id bigint generated always as identity primary key,
  brand text,
  name text not null,
  name_norm text not null,
  barcode text unique,
  serving_desc text,
  serving_g numeric(7,1),
  per_serving jsonb not null default '{}',
  per_100g jsonb not null default '{}',
  source_id bigint not null references public.nutrient_sources(id),
  source_code text,
  region_key text,                                 -- country or city for chain menus
  created_at timestamptz not null default now()
);
create index if not exists products_name_trgm on public.products using gin (name_norm gin_trgm_ops);

-- ---------- resolution cache (Nutrition Resolver output) ----------
create table if not exists public.nutrition_resolutions (
  id bigint generated always as identity primary key,
  key_hash text not null unique,                   -- sha256(norm dish | portion | place | region_key | rules version)
  query jsonb not null,                            -- {dish, portion, place?, region_key}
  food_id bigint references public.foods(id) on delete set null,
  product_id bigint references public.products(id) on delete set null,
  recipe_id bigint references public.recipes(id) on delete set null,
  provenance text not null check (provenance in ('declared','indb','usda','web_published','derived','demo','estimate','user')),
  nutrition jsonb not null,                        -- point values per portion
  nutrition_range jsonb,                           -- {kcal:[lo,hi], ...}
  provenance_chain jsonb not null default '[]',
  sources jsonb not null default '[]',             -- [{source_id, title, url, attribution}]
  confidence numeric(3,2) not null,
  status text not null default 'final' check (status in ('provisional','final')),
  upgrade_task_id uuid references public.ai_tasks(id) on delete set null,
  expires_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index if not exists nutrition_resolutions_food on public.nutrition_resolutions(food_id) where food_id is not null;

-- Resolution links on existing v1 rows (so UI can show sources and upgrade in place).
alter table public.menu_items add column if not exists resolution_id bigint references public.nutrition_resolutions(id) on delete set null;
alter table public.menu_items add column if not exists page_no int;
alter table public.menu_items add column if not exists extract_confidence jsonb;   -- per-field confidence from Document AI Extract
alter table public.menu_items add column if not exists source_location jsonb;      -- bbox/page from Extract
alter table public.menu_items add column if not exists veg_flag text check (veg_flag in ('veg','nonveg','egg','unknown'));
alter table public.menu_items add column if not exists user_edited boolean not null default false;
alter table public.reco_items add column if not exists resolution_id bigint references public.nutrition_resolutions(id) on delete set null;
alter table public.reco_items add column if not exists is_anchor boolean not null default false;    -- named-dish priority
alter table public.reco_items add column if not exists components jsonb not null default '[]';      -- meal combo parts
alter table public.reco_items add column if not exists nutrition_range jsonb;
alter table public.reco_items add column if not exists sources jsonb not null default '[]';
alter table public.meal_log_items add column if not exists resolution_id bigint references public.nutrition_resolutions(id) on delete set null;
alter table public.meal_log_items add column if not exists sources jsonb not null default '[]';

-- ---------- embeddings (dimension fixed in phase B0 spike; HNSW index added in B2 once known) ----------
create table if not exists public.food_embeddings (
  entity_type text not null check (entity_type in ('food','ingredient','product','memory')),
  entity_id text not null,                         -- bigint ids as text; uuid for memory
  model text not null,                             -- e.g. 'embeddinggemma-2'
  dims int not null,
  content text not null,                           -- text that was embedded
  embedding vector not null,
  created_at timestamptz not null default now(),
  primary key (entity_type, entity_id, model)
);

-- ---------- meal templates (combo composer) ----------
create table if not exists public.meal_templates (
  id bigint generated always as identity primary key,
  name text not null unique,                       -- 'dal_roti_salad'
  slots jsonb not null,                            -- [{role:'main',family:'dal'},{role:'carb_base'},{role:'side',optional:true}]
  cuisine text,
  slot_of_day text[] not null default '{}',
  region_states text[] not null default '{}'
);

-- ---------- agent policy tables ----------
create table if not exists public.trusted_domains (
  domain text primary key,
  category text not null check (category in ('brand','chain_menu','public_database','authority','recipe_publisher')),
  region_key text,
  active boolean not null default true,
  notes text,
  updated_at timestamptz not null default now()
);

create table if not exists public.nutrition_rules (
  key text not null,                               -- 'density_bounds','portion_standards','yield_factors','combo_rules'
  version int not null,
  value jsonb not null,
  active boolean not null default false,
  created_at timestamptz not null default now(),
  primary key (key, version)
);
create unique index if not exists nutrition_rules_one_active on public.nutrition_rules(key) where active;

-- ---------- RLS: reference data is world-readable; writes via service connection ----------
do $$
declare t text;
begin
  foreach t in array array['nutrient_sources','ingredients','ingredient_nutrients','recipes','recipe_ingredients',
                           'products','nutrition_resolutions','meal_templates','nutrition_rules'] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('drop policy if exists ref_read on public.%I', t);
    execute format('create policy ref_read on public.%I for select using (true)', t);
  end loop;
end $$;
alter table public.food_embeddings enable row level security;   -- service-only (contains memory vectors)
alter table public.trusted_domains enable row level security;   -- service-only

-- ---------- seed dataset sources (licence_status stays 'pending' until verified) ----------
insert into public.nutrient_sources (kind, code, publisher, title, url, licence, attribution) values
 ('dataset','indb','INDB authors','Indian Nutrient Databank','https://github.com/lindsayjaacks/Indian-Nutrient-Databank-INDB-',null,'Indian Nutrient Databank (INDB)'),
 ('dataset','indb_us_fct','INDB authors','INDB US food composition sheet',null,null,'INDB (US FCT sheet)'),
 ('dataset','indb_uk_fct','INDB authors','INDB UK food composition sheet',null,null,'INDB (UK FCT sheet)'),
 ('dataset','indb_usda_nrf','INDB authors','INDB USDA nutrient retention factors',null,null,'INDB (USDA retention factors)'),
 ('dataset','usda_foundation','USDA ARS','FoodData Central — Foundation Foods','https://fdc.nal.usda.gov/',null,'USDA FoodData Central'),
 ('dataset','usda_sr_legacy','USDA ARS','FoodData Central — SR Legacy','https://fdc.nal.usda.gov/',null,'USDA FoodData Central'),
 ('dataset','usda_fndds','USDA ARS','FoodData Central — FNDDS','https://fdc.nal.usda.gov/',null,'USDA FoodData Central'),
 ('dataset','usda_branded','USDA ARS','FoodData Central — Branded Foods','https://fdc.nal.usda.gov/',null,'USDA FoodData Central')
on conflict (code) do nothing;
