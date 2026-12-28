from __future__ import annotations

from .base import Repo

FOOD_COLS = ("id, source, source_code, name, name_norm, aliases, category, region_states, diet, tags, serving_g, "
             "serving_desc, kcal_100, protein_100, carbs_100, fat_100, fibre_100, sugar_100, sodium_100, sfa_100")
FOOD_COLS += (", kcal_serving, protein_serving, carbs_serving, fat_serving, fibre_serving, sugar_serving, "
              "sodium_serving, sfa_serving, dataset_source, source_url, nutrients_per_100g, nutrients_per_serving")


class FoodsRepo(Repo):
    async def search_sources(self, name_norm: str, sources: list[str], limit: int = 8) -> list[dict]:
        """Trigram + alias search restricted to `foods.source` values (resolver ladder: INDB, then USDA).
        Ties on similarity prefer shorter names (the generic dish over a variant)."""
        return await self.all(
            f"select {FOOD_COLS}, role, family, cuisine, source_id, greatest(similarity(name_norm, %(q)s), "
            f"  case when aliases @> array[%(q)s]::text[] then 1.0 else 0 end) as sim "
            f"from foods where source = any(%(s)s) and (name_norm %% %(q)s or aliases @> array[%(q)s]::text[]) "
            f"order by sim desc, length(name) limit %(n)s", {"q": name_norm, "s": sources, "n": limit})

    async def search(self, name_norm: str, limit: int = 5) -> list[dict]:
        """Trigram + alias search. Returns rows with `sim` (0..1). `aliases @> array[q]` uses the GIN index."""
        return await self.all(
            f"select {FOOD_COLS}, greatest(similarity(name_norm, %(q)s), "
            f"  case when aliases @> array[%(q)s]::text[] then 1.0 else 0 end) as sim "
            f"from foods where name_norm %% %(q)s or aliases @> array[%(q)s]::text[] "
            f"order by sim desc limit %(n)s", {"q": name_norm, "n": limit})

    async def count(self) -> int:
        row = await self.one("select count(*) as n from foods")
        return int(row["n"]) if row else 0

    async def by_ids(self, ids: list[int]) -> list[dict]:
        if not ids:
            return []
        return await self.all(f"select {FOOD_COLS} from foods where id = any(%s)", (ids,))

    async def by_category(self, category: str, *, exclude_ids: list[int], limit: int = 12,
                          region_state: str | None = None) -> list[dict]:
        return await self.all(
            f"select {FOOD_COLS} from foods where category=%(c)s and not (id = any(%(x)s)) "
            f"order by (%(r)s::text is not null and %(r)s = any(region_states)) desc, random() limit %(n)s",
            {"c": category, "x": exclude_ids or [0], "n": limit, "r": region_state})

    async def by_tokens(self, tokens: list[str], limit: int = 20) -> list[dict]:
        """Dishes whose name, aliases, or imported INDB ingredient rows mention a token."""
        if not tokens:
            return []
        pats = [f"%{t}%" for t in tokens]
        return await self.all(
            f"select {FOOD_COLS}, (select count(*) from unnest(%(p)s::text[]) as token(pattern) "
            f"  where f.name_norm ilike token.pattern "
            f"  or exists (select 1 from unnest(f.aliases) as alias(value) where alias.value ilike token.pattern) "
            f"  or exists (select 1 from food_ingredients i where i.food_id=f.id "
            f"             and i.ingredient_norm ilike token.pattern)) as hits "
            f"from foods f where f.name_norm ilike any(%(p)s::text[]) "
            f"or exists (select 1 from unnest(f.aliases) as alias(value) where alias.value ilike any(%(p)s::text[])) "
            f"or exists (select 1 from food_ingredients i where i.food_id=f.id "
            f"           and i.ingredient_norm ilike any(%(p)s::text[])) "
            f"order by hits desc, random() limit %(n)s",
            {"p": pats, "n": limit})

    async def for_discovery(self, limit: int = 100) -> list[dict]:
        return await self.all(f"select {FOOD_COLS} from foods order by "
                              "(source='indb') desc, id limit %s", (limit,))

    async def recipe_ingredients(self, food_id: int) -> list[dict]:
        return await self.all("select ingredient, grams from food_ingredients where food_id=%s "
                              "order by id", (food_id,))
