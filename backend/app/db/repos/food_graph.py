"""Food graph (007/009): sources, aliases, recipes, resolutions, embeddings.

Numbers stored here are computed by code (resolver) — never written straight from model output.
"""
from __future__ import annotations

from typing import Any, Sequence

from psycopg.types.json import Jsonb

from app.domain.vocab import EmbeddingEntity, NutrientSourceKind, Provenance, RecipeOrigin, ResolutionStatus

GEMMA2_MODEL = "embeddinggemma-2"
GEMMA2_DIMS = 768          # documented; B0 spike s03 must confirm before B2 backfill


def _vec(values: Sequence[float]) -> str:
    return "[" + ",".join(repr(float(v)) for v in values) + "]"


class FoodGraphRepo:
    def __init__(self, conn):
        self.c = conn

    # ---- sources ----
    def dataset_source(self, code: str) -> dict | None:
        return self.c.execute("select * from public.nutrient_sources where code = %s", (code,)).fetchone()

    def upsert_web_source(self, *, url: str, title: str | None, publisher: str | None,
                          attribution: str | None, region_key: str | None,
                          kind: NutrientSourceKind | str = NutrientSourceKind.web_page) -> dict:
        """Web pages are unique by URL (partial index nutrient_sources_web_url). Re-fetch refreshes metadata."""
        k = NutrientSourceKind(kind).value
        if k != "web_page":
            return self.c.execute(
                """insert into public.nutrient_sources (kind, url, title, publisher, attribution, region_key)
                   values (%s, %s, %s, %s, %s, %s) returning *""",
                (k, url, title, publisher, attribution, region_key)).fetchone()
        return self.c.execute(
            """insert into public.nutrient_sources (kind, url, title, publisher, attribution, region_key)
               values ('web_page', %s, %s, %s, %s, %s)
               on conflict (url) where kind = 'web_page' and url is not null
               do update set title = coalesce(excluded.title, nutrient_sources.title),
                             publisher = coalesce(excluded.publisher, nutrient_sources.publisher),
                             attribution = coalesce(excluded.attribution, nutrient_sources.attribution),
                             region_key = coalesce(excluded.region_key, nutrient_sources.region_key),
                             retrieved_at = now()
               returning *""", (url, title, publisher, attribution, region_key)).fetchone()

    def is_trusted_domain(self, domain: str, region_key: str | None = None) -> dict | None:
        return self.c.execute(
            """select * from public.trusted_domains where domain = %s and active
                 and (region_key is null or %s::text is null or %s like region_key || '%%')""",
            (domain.lower(), region_key, region_key)).fetchone()

    # ---- foods (dish table) ----
    def find_food_exact(self, name_norm: str) -> dict | None:
        """Exact name or alias hit. Fuzzy (pg_trgm) search stays in the v1 FoodRepo; semantic in search_embeddings."""
        return self.c.execute(
            """select * from public.foods where name_norm = %s or %s = any(aliases)
                order by (name_norm = %s) desc, (source = 'indb') desc, id limit 1""",
            (name_norm, name_norm, name_norm)).fetchone()

    def foods_by_family(self, family: str, limit: int = 20) -> list[dict]:
        return self.c.execute("select * from public.foods where family = %s order by id limit %s",
                              (family, limit)).fetchall()

    # ---- recipes ----
    def active_recipe(self, food_id: int) -> dict | None:
        """Best active recipe: indb > fndds > user > derived. Includes lines with ingredient names."""
        r = self.c.execute(
            """select * from public.recipes where food_id = %s and status = 'active'
                order by array_position(array['indb','fndds','user','derived'], origin), version desc limit 1""",
            (food_id,)).fetchone()
        if r:
            r["lines"] = self.c.execute(
                """select ri.*, i.canonical_name, i.allergen_classes, i.diet_flags
                     from public.recipe_ingredients ri join public.ingredients i on i.id = ri.ingredient_id
                    where ri.recipe_id = %s order by ri.grams_raw desc""", (r["id"],)).fetchall()
        return r

    def save_recipe(self, *, food_id: int, origin: RecipeOrigin | str, lines: list[dict[str, Any]],
                    servings: float = 1, serving_g: float | None = None, cooked_weight_g: float | None = None,
                    method_tags: list[str] | None = None, confidence: float = 0.7,
                    source_ids: list[int] | None = None, created_by_task=None) -> dict:
        """Supersede the active recipe of the same origin and insert a new version.
        lines: [{ingredient_id, raw_name, grams_raw, mapping_confidence?, food_ingredient_id?}]"""
        o = RecipeOrigin(origin).value
        if not lines:
            raise ValueError("a recipe needs at least one ingredient line")
        prev = self.c.execute(
            """update public.recipes set status = 'superseded'
                where food_id = %s and origin = %s and status = 'active' returning version""", (food_id, o)).fetchone()
        r = self.c.execute(
            """insert into public.recipes (food_id, origin, servings, serving_g, cooked_weight_g, method_tags,
                                           confidence, version, source_ids, created_by_task)
               values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning *""",
            (food_id, o, servings, serving_g, cooked_weight_g, method_tags or [], confidence,
             (prev["version"] + 1) if prev else 1, source_ids or [], created_by_task)).fetchone()
        with self.c.cursor() as cur:
            cur.executemany(
                """insert into public.recipe_ingredients (recipe_id, ingredient_id, raw_name, grams_raw,
                                                          mapping_confidence, food_ingredient_id)
                   values (%s, %s, %s, %s, %s, %s)""",
                [(r["id"], ln["ingredient_id"], ln["raw_name"], ln["grams_raw"], ln.get("mapping_confidence", 1.0),
                  ln.get("food_ingredient_id")) for ln in lines])
        return r

    def ingredient_by_name(self, name_norm: str) -> dict | None:
        return self.c.execute(
            "select * from public.ingredients where name_norm = %s or %s = any(aliases) limit 1",
            (name_norm, name_norm)).fetchone()

    def ingredient_nutrients(self, ingredient_ids: list[int]) -> list[dict]:
        """All per-100 g rows for the ingredients with their source code; resolver picks by source priority."""
        return self.c.execute(
            """select n.*, s.code as source_code_ds, s.attribution
                 from public.ingredient_nutrients n join public.nutrient_sources s on s.id = n.source_id
                where n.ingredient_id = any(%s)""", (ingredient_ids,)).fetchall()

    # ---- resolutions (resolver cache) ----
    def get_resolution(self, key_hash: str) -> dict | None:
        return self.c.execute(
            "select * from public.nutrition_resolutions where key_hash = %s and (expires_at is null or expires_at > now())",
            (key_hash,)).fetchone()

    def put_resolution(self, *, key_hash: str, query: dict, provenance: Provenance | str, nutrition: dict,
                       confidence: float, sources: list[dict], status: ResolutionStatus | str = "final",
                       food_id: int | None = None, product_id: int | None = None, recipe_id: int | None = None,
                       nutrition_range: dict | None = None, provenance_chain: list | None = None,
                       upgrade_task_id=None, expires_at=None) -> dict:
        """Upsert by key_hash. A 'final' row is never downgraded by a later 'provisional' write."""
        p, s = Provenance(provenance).value, ResolutionStatus(status).value
        if p not in ("user", "demo", "estimate") and not sources:
            raise ValueError(f"provenance {p} requires sources")
        return self.c.execute(
            """insert into public.nutrition_resolutions
                 (key_hash, query, food_id, product_id, recipe_id, provenance, nutrition, nutrition_range,
                  provenance_chain, sources, confidence, status, upgrade_task_id, expires_at)
               values (%(k)s, %(q)s, %(f)s, %(pr)s, %(r)s, %(p)s, %(n)s, %(nr)s, %(pc)s, %(src)s, %(c)s, %(s)s, %(u)s, %(x)s)
               on conflict (key_hash) do update set
                 food_id = excluded.food_id, product_id = excluded.product_id, recipe_id = excluded.recipe_id,
                 provenance = excluded.provenance, nutrition = excluded.nutrition,
                 nutrition_range = excluded.nutrition_range, provenance_chain = excluded.provenance_chain,
                 sources = excluded.sources, confidence = excluded.confidence, status = excluded.status,
                 upgrade_task_id = excluded.upgrade_task_id, expires_at = excluded.expires_at, updated_at = now()
               where not (nutrition_resolutions.status = 'final' and excluded.status = 'provisional')
               returning *""",
            {"k": key_hash, "q": Jsonb(query), "f": food_id, "pr": product_id, "r": recipe_id, "p": p,
             "n": Jsonb(nutrition), "nr": Jsonb(nutrition_range) if nutrition_range else None,
             "pc": Jsonb(provenance_chain or []), "src": Jsonb(sources), "c": confidence, "s": s,
             "u": upgrade_task_id, "x": expires_at}).fetchone() or self.get_resolution(key_hash)

    # ---- embeddings (009 index: model='embeddinggemma-2', embedding::vector(768)) ----
    def upsert_embedding(self, entity_type: EmbeddingEntity | str, entity_id: str | int, content: str,
                         embedding: Sequence[float], model: str = GEMMA2_MODEL) -> None:
        self.c.execute(
            """insert into public.food_embeddings (entity_type, entity_id, model, dims, content, embedding)
               values (%s, %s, %s, %s, %s, %s::vector)
               on conflict (entity_type, entity_id, model)
               do update set content = excluded.content, embedding = excluded.embedding, dims = excluded.dims,
                             created_at = now()""",
            (EmbeddingEntity(entity_type).value, str(entity_id), model, len(embedding), content, _vec(embedding)))

    def search_embeddings(self, entity_type: EmbeddingEntity | str, query_vec: Sequence[float],
                          limit: int = 20) -> list[dict]:
        """Cosine kNN on the 009 partial expression index. Expression and predicate must match the index."""
        if len(query_vec) != GEMMA2_DIMS:
            raise ValueError(f"query vector has {len(query_vec)} dims, index expects {GEMMA2_DIMS}")
        return self.c.execute(
            """select entity_id, content, 1 - (embedding::vector(768) <=> %(q)s::vector(768)) as similarity
                 from public.food_embeddings
                where entity_type = %(t)s and model = 'embeddinggemma-2'
                order by embedding::vector(768) <=> %(q)s::vector(768)
                limit %(n)s""",
            {"q": _vec(query_vec), "t": EmbeddingEntity(entity_type).value, "n": limit}).fetchall()

    # ---- rules & templates (B2) ----
    def active_rule(self, key: str) -> dict | None:
        return self.c.execute("select * from public.nutrition_rules where key = %s and active", (key,)).fetchone()

    def put_rule(self, key: str, version: int, value: dict, activate: bool = True) -> None:
        """Insert (or replace the value of) one rule version; activating deactivates the other versions."""
        self.c.execute(
            """insert into public.nutrition_rules (key, version, value, active) values (%s, %s, %s, false)
               on conflict (key, version) do update set value = excluded.value""", (key, version, Jsonb(value)))
        if activate:
            self.c.execute("update public.nutrition_rules set active = false where key = %s and version <> %s and active",
                           (key, version))
            self.c.execute("update public.nutrition_rules set active = true where key = %s and version = %s", (key, version))

    def upsert_template(self, t: dict) -> None:
        self.c.execute(
            """insert into public.meal_templates (name, slots, cuisine, slot_of_day, region_states)
               values (%s, %s, %s, %s, %s)
               on conflict (name) do update set slots = excluded.slots, cuisine = excluded.cuisine,
                   slot_of_day = excluded.slot_of_day, region_states = excluded.region_states""",
            (t["name"], Jsonb(t["slots"]), t.get("cuisine"), t.get("slot_of_day", []), t.get("region_states", [])))

    # ---- search (B2). Uses pg_trgm `%` (index-backed on Supabase). ----
    def search_foods(self, q_norm: str, limit: int = 8) -> list[dict]:
        """Exact name/alias hits first, then trigram neighbours. Caller reranks (RapidFuzz, ≥ 0.84 like v1)."""
        return self.c.execute(
            """select f.*, similarity(f.name_norm, %(q)s) as sim
                 from public.foods f
                where f.name_norm = %(q)s or %(q)s = any(f.aliases) or f.name_norm %% %(q)s
                order by (f.name_norm = %(q)s or %(q)s = any(f.aliases)) desc, sim desc,
                         array_position(array['indb','usda'], f.source) nulls last, f.id
                limit %(n)s""", {"q": q_norm, "n": limit}).fetchall()

    def search_products(self, q_norm: str, region_key: str | None, brand_norm: str | None = None,
                        limit: int = 8) -> list[dict]:
        """Region-scoped first (city → state → country prefix match), then unscoped."""
        return self.c.execute(
            """select p.*, s.code as source_code_ds, s.kind as source_kind, s.title as source_title, s.url as source_url,
                      s.attribution as source_attribution, similarity(p.name_norm, %(q)s) as sim
                 from public.products p join public.nutrient_sources s on s.id = p.source_id
                where (p.name_norm = %(q)s or p.name_norm %% %(q)s)
                  and (%(b)s::text is null or lower(coalesce(p.brand, '')) like '%%' || %(b)s || '%%')
                  and (p.region_key is null or %(r)s::text is null or %(r)s like p.region_key || '%%')
                order by (p.region_key is not null) desc, length(coalesce(p.region_key, '')) desc, sim desc
                limit %(n)s""", {"q": q_norm, "r": region_key, "b": brand_norm, "n": limit}).fetchall()

    def search_ingredients(self, q_norm: str, limit: int = 12) -> list[dict]:
        """B6 map_ingredients: exact name/alias first, then trigram neighbours; with the dataset codes that have
        composition rows (empty = no numbers for this ingredient). Caller reranks."""
        return self.c.execute(
            """select i.id, i.canonical_name, i.name_norm, i.aliases, i.diet_flags, i.allergen_classes,
                      similarity(i.name_norm, %(q)s) as sim,
                      coalesce(array_agg(distinct s.code) filter (where s.code is not null), '{}') as source_codes
                 from public.ingredients i
                 left join public.ingredient_nutrients n on n.ingredient_id = i.id
                 left join public.nutrient_sources s on s.id = n.source_id
                where i.name_norm = %(q)s or %(q)s = any(i.aliases) or i.name_norm %% %(q)s
                group by i.id
                order by (i.name_norm = %(q)s or %(q)s = any(i.aliases)) desc, sim desc, i.id
                limit %(n)s""", {"q": q_norm, "n": limit}).fetchall()

    def ingredients_by_ids(self, ids: list[int]) -> list[dict]:
        return self.c.execute("select * from public.ingredients where id = any(%s)", (list(ids),)).fetchall()

    def food(self, food_id: int) -> dict | None:
        return self.c.execute("select * from public.foods where id = %s", (food_id,)).fetchone()

    def source_by_id(self, source_id: int) -> dict | None:
        return self.c.execute("select * from public.nutrient_sources where id = %s", (source_id,)).fetchone()

    # ---- ingest helpers (B2) ----
    def upsert_ingredient(self, *, canonical_name: str, name_norm: str, aliases: list[str] | None = None,
                          food_group: str | None = None) -> int:
        return self.c.execute(
            """insert into public.ingredients (canonical_name, name_norm, aliases, food_group)
               values (%s, %s, %s, %s)
               on conflict (name_norm) do update set
                 aliases = (select array(select distinct unnest(ingredients.aliases || excluded.aliases))),
                 food_group = coalesce(ingredients.food_group, excluded.food_group)
               returning id""", (canonical_name, name_norm, aliases or [], food_group)).fetchone()["id"]

    def upsert_ingredient_nutrients(self, ingredient_id: int, source_id: int, per_100g: dict,
                                    source_code: str | None = None, retention_profile: str | None = None) -> None:
        self.c.execute(
            """insert into public.ingredient_nutrients (ingredient_id, source_id, source_code, per_100g, retention_profile)
               values (%s, %s, %s, %s, %s)
               on conflict (ingredient_id, source_id) do update set per_100g = excluded.per_100g,
                 source_code = excluded.source_code,
                 retention_profile = coalesce(excluded.retention_profile, ingredient_nutrients.retention_profile)""",
            (ingredient_id, source_id, source_code, Jsonb(per_100g), retention_profile))

    def recipe_lines_with_nutrients(self, recipe_id: int) -> list[dict]:
        """One row per recipe line with every available per-100 g source (json array) for precedence + range."""
        return self.c.execute(
            """select ri.id, ri.ingredient_id, ri.raw_name, ri.grams_raw, ri.mapping_confidence,
                      coalesce(json_agg(json_build_object('per_100g', n.per_100g, 'source_code', s.code,
                                                          'retention_profile', n.retention_profile))
                               filter (where n.id is not null), '[]') as sources
                 from public.recipe_ingredients ri
                 left join public.ingredient_nutrients n on n.ingredient_id = ri.ingredient_id
                 left join public.nutrient_sources s on s.id = n.source_id
                where ri.recipe_id = %s group by ri.id order by ri.grams_raw desc""", (recipe_id,)).fetchall()

    def set_food_class(self, food_id: int, *, role: str | None, family: str | None, cuisine: str | None,
                       source_id: int | None = None, overwrite: bool = False) -> None:
        """Fill classification; existing non-null values are kept unless overwrite (manual fixes survive re-ingest)."""
        if overwrite:
            self.c.execute("""update public.foods set role = %s, family = %s, cuisine = %s,
                                     source_id = coalesce(%s, source_id), updated_at = now() where id = %s""",
                           (role, family, cuisine, source_id, food_id))
        else:
            self.c.execute("""update public.foods set role = coalesce(role, %s), family = coalesce(family, %s),
                                     cuisine = coalesce(cuisine, %s), source_id = coalesce(source_id, %s),
                                     updated_at = now() where id = %s""",
                           (role, family, cuisine, source_id, food_id))
