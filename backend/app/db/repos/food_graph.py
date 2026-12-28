"""Food knowledge graph (ARCHITECTURE-v3.1 §3, migration 007): nutrient sources, ingredients and their per-100 g
composition, versioned recipes, products, the Nutrition Resolver cache, embeddings and the agent policy tables.

`public.foods` stays the dish table (FoodsRepo). Names passed as `name_norm` must already be normalised by the
caller (app.services.nutrition.text.normalise), as in FoodsRepo.search."""
from __future__ import annotations

import hashlib
from collections.abc import Sequence
from typing import Any

from app.domain.models import Provenance, RecipeOrigin, ResolutionStatus, SourceKind

from .base import J, Conn, Repo, inserted

SOURCE = ("id, kind, code, publisher, title, url, licence, licence_status, attribution, region_key, retrieved_at")
INGREDIENT = "id, canonical_name, name_norm, aliases, food_group, allergen_classes, diet_flags"
RECIPE = ("id, food_id, origin, servings, serving_g, cooked_weight_g, method_tags, confidence, version, status, "
          "source_ids, created_by_task::text, created_at")
PRODUCT = ("id, brand, name, name_norm, barcode, serving_desc, serving_g, per_serving, per_100g, source_id, "
           "source_code, region_key")
RESOLUTION = ("id, key_hash, query, food_id, product_id, recipe_id, provenance, nutrition, nutrition_range, "
              "provenance_chain, sources, confidence, status, upgrade_task_id::text, expires_at, created_at, updated_at")
ORIGIN_PRECEDENCE = "case origin when 'indb' then 1 when 'fndds' then 2 when 'derived' then 3 else 4 end"


def resolution_key(dish_norm: str, portion: str, *, place: str | None = None, region_key: str | None = None,
                   rules_version: int = 1) -> str:
    """Cache key of nutrition_resolutions: sha256(norm dish | portion | place | region_key | rules version)."""
    parts = [dish_norm, portion, place or "", region_key or "", str(rules_version)]
    return hashlib.sha256("|".join(" ".join(p.lower().split()) for p in parts).encode()).hexdigest()


def vector_literal(values: Sequence[float]) -> str:
    return "[" + ",".join(repr(float(v)) for v in values) + "]"


class FoodGraphRepo(Repo):
    # ---------- sources ----------
    async def source_by_code(self, code: str) -> dict | None:
        return await self.one(f"select {SOURCE} from nutrient_sources where code=%s", (code,))

    async def sources(self, ids: list[int]) -> list[dict]:
        return await self.all(f"select {SOURCE} from nutrient_sources where id = any(%s)", (ids,)) if ids else []

    async def upsert_web_source(self, url: str, *, title: str | None = None, publisher: str | None = None,
                                attribution: str | None = None, licence: str | None = None,
                                region_key: str | None = None, conn: Conn | None = None) -> dict:
        """One row per web page (deduped by URL); refreshing a page updates its details and retrieved_at."""
        return inserted(await self.one(
            f"insert into nutrient_sources (kind, url, title, publisher, attribution, licence, region_key) "
            f"values ('web_page', %s, %s, %s, %s, %s, %s) "
            f"on conflict (url) where kind = 'web_page' and url is not null do update set "
            f"  title=coalesce(excluded.title, nutrient_sources.title), "
            f"  publisher=coalesce(excluded.publisher, nutrient_sources.publisher), "
            f"  attribution=coalesce(excluded.attribution, nutrient_sources.attribution), "
            f"  licence=coalesce(excluded.licence, nutrient_sources.licence), "
            f"  region_key=coalesce(excluded.region_key, nutrient_sources.region_key), retrieved_at=now() "
            f"returning {SOURCE}", (url, title, publisher, attribution, licence, region_key), conn=conn))

    async def add_source(self, kind: SourceKind, *, title: str | None = None, url: str | None = None,
                         publisher: str | None = None, attribution: str | None = None,
                         region_key: str | None = None, conn: Conn | None = None) -> dict:
        """Menu photos, brand labels, user entries: one row each (web pages go through upsert_web_source)."""
        if kind == "web_page":
            raise ValueError("use upsert_web_source for web pages")
        return inserted(await self.one(
            f"insert into nutrient_sources (kind, title, url, publisher, attribution, region_key) "
            f"values (%s, %s, %s, %s, %s, %s) returning {SOURCE}",
            (kind, title, url, publisher, attribution, region_key), conn=conn))

    # ---------- ingredients ----------
    async def upsert_ingredient(self, canonical_name: str, name_norm: str, *, aliases: Sequence[str] = (),
                                food_group: str | None = None, allergen_classes: Sequence[str] = (),
                                diet_flags: Sequence[str] = (), conn: Conn | None = None) -> dict:
        return inserted(await self.one(
            f"insert into ingredients (canonical_name, name_norm, aliases, food_group, allergen_classes, diet_flags) "
            f"values (%s, %s, %s, %s, %s, %s) on conflict (name_norm) do update set "
            f"  canonical_name=excluded.canonical_name, "
            f"  aliases=(select array(select distinct unnest(ingredients.aliases || excluded.aliases))), "
            f"  food_group=coalesce(excluded.food_group, ingredients.food_group), "
            f"  allergen_classes=excluded.allergen_classes, diet_flags=excluded.diet_flags "
            f"returning {INGREDIENT}",
            (canonical_name, name_norm, list(aliases), food_group, list(allergen_classes), list(diet_flags)),
            conn=conn))

    async def search_ingredients(self, name_norm: str, limit: int = 10) -> list[dict]:
        """Trigram + alias match, best first (`sim` 0..1); the candidate list for map_ingredients."""
        return await self.all(
            f"select {INGREDIENT}, greatest(similarity(name_norm, %(q)s), "
            f"  case when aliases @> array[%(q)s]::text[] then 1.0 else 0 end) as sim "
            f"from ingredients where name_norm %% %(q)s or aliases @> array[%(q)s]::text[] "
            f"order by sim desc limit %(n)s", {"q": name_norm, "n": limit})

    async def set_ingredient_nutrients(self, ingredient_id: int, source_id: int, per_100g: dict, *,
                                       source_code: str | None = None, retention_profile: str | None = None,
                                       conn: Conn | None = None) -> None:
        await self.exec(
            "insert into ingredient_nutrients (ingredient_id, source_id, source_code, per_100g, retention_profile) "
            "values (%s, %s, %s, %s, %s) on conflict (ingredient_id, source_id) do update set "
            "source_code=excluded.source_code, per_100g=excluded.per_100g, retention_profile=excluded.retention_profile",
            (ingredient_id, source_id, source_code, J(per_100g), retention_profile), conn=conn)

    async def ingredient_nutrients(self, ingredient_ids: list[int]) -> list[dict]:
        """Every source's composition for these ingredients; the resolver applies the §3.2 precedence."""
        if not ingredient_ids:
            return []
        return await self.all(
            "select n.ingredient_id, n.source_id, s.code as source_code_dataset, n.source_code, n.per_100g, "
            "n.retention_profile from ingredient_nutrients n join nutrient_sources s on s.id = n.source_id "
            "where n.ingredient_id = any(%s)", (ingredient_ids,))

    # ---------- recipes ----------
    async def create_recipe(self, food_id: int, origin: RecipeOrigin, ingredients: list[dict], *,
                            servings: float = 1, serving_g: float | None = None, cooked_weight_g: float | None = None,
                            method_tags: Sequence[str] = (), confidence: float = 0.7, source_ids: Sequence[int] = (),
                            created_by_task: str | None = None, conn: Conn | None = None) -> dict:
        """Add the next version for (food, origin) and make it the active one; the previous active version is
        superseded. `ingredients`: [{ingredient_id, raw_name, grams_raw, mapping_confidence?, food_ingredient_id?}]."""
        async with self._use(conn, tx=True) as c:
            await self.exec("update recipes set status='superseded' where food_id=%s and origin=%s and status='active'",
                            (food_id, origin), conn=c)
            recipe = inserted(await self.one(
                f"insert into recipes (food_id, origin, servings, serving_g, cooked_weight_g, method_tags, confidence, "
                f"  version, source_ids, created_by_task) "
                f"select %(f)s, %(o)s, %(s)s, %(sg)s, %(cw)s, %(m)s, %(c)s, coalesce(max(version), 0) + 1, %(src)s, "
                f"  %(task)s from recipes where food_id=%(f)s and origin=%(o)s returning {RECIPE}",
                {"f": food_id, "o": origin, "s": servings, "sg": serving_g, "cw": cooked_weight_g,
                 "m": list(method_tags), "c": confidence, "src": list(source_ids), "task": created_by_task}, conn=c))
            async with c.cursor() as cur:
                await cur.executemany(
                    "insert into recipe_ingredients (recipe_id, ingredient_id, raw_name, grams_raw, mapping_confidence, "
                    "food_ingredient_id) values (%s, %s, %s, %s, %s, %s)",
                    [(recipe["id"], i["ingredient_id"], i["raw_name"], i["grams_raw"], i.get("mapping_confidence", 1.0),
                      i.get("food_ingredient_id")) for i in ingredients])
            return {**recipe, "ingredients": await self._recipe_ingredients(recipe["id"], conn=c)}

    async def active_recipe(self, food_id: int, origin: RecipeOrigin | None = None) -> dict | None:
        """The active recipe for a dish; without `origin`, INDB > FNDDS > derived > user."""
        recipe = await self.one(
            f"select {RECIPE} from recipes where food_id=%(f)s and status='active' "
            f"and (%(o)s::text is null or origin=%(o)s) order by {ORIGIN_PRECEDENCE} limit 1",
            {"f": food_id, "o": origin})
        if recipe is None:
            return None
        return {**recipe, "ingredients": await self._recipe_ingredients(recipe["id"])}

    async def _recipe_ingredients(self, recipe_id: int, *, conn: Conn | None = None) -> list[dict]:
        return await self.all(
            "select ri.ingredient_id, i.canonical_name, ri.raw_name, ri.grams_raw, ri.mapping_confidence, "
            "ri.food_ingredient_id from recipe_ingredients ri join ingredients i on i.id = ri.ingredient_id "
            "where ri.recipe_id=%s order by ri.id", (recipe_id,), conn=conn)

    # ---------- products ----------
    async def upsert_product(self, name: str, name_norm: str, *, source_id: int, brand: str | None = None,
                             barcode: str | None = None, serving_desc: str | None = None,
                             serving_g: float | None = None, per_serving: dict | None = None,
                             per_100g: dict | None = None, source_code: str | None = None,
                             region_key: str | None = None, conn: Conn | None = None) -> dict:
        """Products with a barcode are updated in place; without one each call inserts a row."""
        conflict = ("on conflict (barcode) do update set brand=excluded.brand, name=excluded.name, "
                    "name_norm=excluded.name_norm, serving_desc=excluded.serving_desc, serving_g=excluded.serving_g, "
                    "per_serving=excluded.per_serving, per_100g=excluded.per_100g, source_id=excluded.source_id, "
                    "source_code=excluded.source_code, region_key=excluded.region_key " if barcode else "")
        return inserted(await self.one(
            f"insert into products (brand, name, name_norm, barcode, serving_desc, serving_g, per_serving, per_100g, "
            f"source_id, source_code, region_key) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
            f"{conflict}returning {PRODUCT}",
            (brand, name, name_norm, barcode, serving_desc, serving_g, J(per_serving or {}), J(per_100g or {}),
             source_id, source_code, region_key), conn=conn))

    async def product_by_barcode(self, barcode: str) -> dict | None:
        return await self.one(f"select {PRODUCT} from products where barcode=%s", (barcode,))

    async def search_products(self, name_norm: str, limit: int = 10) -> list[dict]:
        return await self.all(
            f"select {PRODUCT}, similarity(name_norm, %(q)s) as sim from products where name_norm %% %(q)s "
            f"order by sim desc limit %(n)s", {"q": name_norm, "n": limit})

    # ---------- resolution cache ----------
    async def get_resolution(self, key_hash: str) -> dict | None:
        return await self.one(f"select {RESOLUTION} from nutrition_resolutions where key_hash=%s "
                              f"and (expires_at is null or expires_at > now())", (key_hash,))

    async def put_resolution(self, key_hash: str, query: dict, *, provenance: Provenance, nutrition: dict,
                             confidence: float, status: ResolutionStatus = "final",
                             nutrition_range: dict | None = None, provenance_chain: list | None = None,
                             sources: list | None = None, food_id: int | None = None, product_id: int | None = None,
                             recipe_id: int | None = None, upgrade_task_id: str | None = None,
                             expires_at: Any = None, conn: Conn | None = None) -> dict | None:
        """Insert or upgrade in place. A final value is never replaced by a provisional one (returns None)."""
        return await self.one(
            f"insert into nutrition_resolutions (key_hash, query, food_id, product_id, recipe_id, provenance, "
            f"  nutrition, nutrition_range, provenance_chain, sources, confidence, status, upgrade_task_id, expires_at) "
            f"values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
            f"on conflict (key_hash) do update set query=excluded.query, food_id=excluded.food_id, "
            f"  product_id=excluded.product_id, recipe_id=excluded.recipe_id, provenance=excluded.provenance, "
            f"  nutrition=excluded.nutrition, nutrition_range=excluded.nutrition_range, "
            f"  provenance_chain=excluded.provenance_chain, sources=excluded.sources, confidence=excluded.confidence, "
            f"  status=excluded.status, upgrade_task_id=excluded.upgrade_task_id, expires_at=excluded.expires_at, "
            f"  updated_at=now() "
            f"where nutrition_resolutions.status = 'provisional' or excluded.status = 'final' returning {RESOLUTION}",
            (key_hash, J(query), food_id, product_id, recipe_id, provenance, J(nutrition),
             J(nutrition_range) if nutrition_range is not None else None, J(provenance_chain or []), J(sources or []),
             confidence, status, upgrade_task_id, expires_at), conn=conn)

    # ---------- embeddings (pgvector; dimension recorded per row until B0 fixes it) ----------
    async def upsert_embedding(self, entity_type: str, entity_id: str, model: str, content: str,
                               embedding: Sequence[float], *, conn: Conn | None = None) -> None:
        await self.exec(
            "insert into food_embeddings (entity_type, entity_id, model, dims, content, embedding) "
            "values (%s, %s, %s, %s, %s, %s::vector) on conflict (entity_type, entity_id, model) do update set "
            "dims=excluded.dims, content=excluded.content, embedding=excluded.embedding, created_at=now()",
            (entity_type, entity_id, model, len(embedding), content, vector_literal(embedding)), conn=conn)

    async def nearest(self, entity_type: str, model: str, embedding: Sequence[float], limit: int = 10) -> list[dict]:
        """Cosine distance (smaller = closer); only rows from the same model and dimension are compared."""
        return await self.all(
            "select entity_id, content, embedding <=> %(v)s::vector as distance from food_embeddings "
            "where entity_type=%(t)s and model=%(m)s and dims=%(d)s order by distance limit %(n)s",
            {"v": vector_literal(embedding), "t": entity_type, "m": model, "d": len(embedding), "n": limit})

    # ---------- agent policy and combo composer ----------
    async def trusted_domains(self, region_key: str | None = None) -> list[dict]:
        """Active allow-list for the Nutrition agent's web_search: global rows plus the region's own."""
        return await self.all(
            "select domain, category, region_key from trusted_domains where active "
            "and (region_key is null or %(r)s::text is null or region_key = %(r)s) order by domain", {"r": region_key})

    async def active_rules(self) -> dict[str, dict]:
        rows = await self.all("select key, version, value from nutrition_rules where active")
        return {r["key"]: {"version": r["version"], "value": r["value"]} for r in rows}

    async def set_rule(self, key: str, version: int, value: dict, *, activate: bool = True,
                       conn: Conn | None = None) -> None:
        """Store `key` at `version`; with `activate` it becomes the single active version of that key."""
        async with self._use(conn, tx=True) as c:
            if activate:
                await self.exec("update nutrition_rules set active=false where key=%s and version<>%s and active",
                                (key, version), conn=c)
            await self.exec(
                "insert into nutrition_rules (key, version, value, active) values (%s, %s, %s, %s) "
                "on conflict (key, version) do update set value=excluded.value, "
                "active=excluded.active or nutrition_rules.active", (key, version, J(value), activate), conn=c)

    async def upsert_meal_template(self, name: str, slots: list[dict], *, cuisine: str | None = None,
                                   slot_of_day: Sequence[str] = (), region_states: Sequence[str] = (),
                                   conn: Conn | None = None) -> None:
        await self.exec(
            "insert into meal_templates (name, slots, cuisine, slot_of_day, region_states) values (%s, %s, %s, %s, %s) "
            "on conflict (name) do update set slots=excluded.slots, cuisine=excluded.cuisine, "
            "slot_of_day=excluded.slot_of_day, region_states=excluded.region_states",
            (name, J(slots), cuisine, list(slot_of_day), list(region_states)), conn=conn)

    async def meal_templates(self, slot: str | None = None) -> list[dict]:
        return await self.all(
            "select id, name, slots, cuisine, slot_of_day, region_states from meal_templates "
            "where %(s)s::text is null or cardinality(slot_of_day) = 0 or %(s)s = any(slot_of_day) order by name",
            {"s": slot})
