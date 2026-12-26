"""Generate native-script dish names so Tamil/Hindi/Kannada... menus match INDB recipes.
Batches ~25 names per Sarvam call to save credits. Resumable (skips foods already done for a language).

  python -m scripts.generate_aliases --langs ta-IN,hi-IN,kn-IN [--limit 200]
"""
import argparse

import psycopg

from app.core.config import get_settings
from app.providers.client import get_client
from app.providers.translate import translate
from app.services.knowledge.normalize import norm

BATCH = 25


def transliterate(text: str, lang: str) -> str:
    """Menus usually *transliterate* dish names (बटर चिकन), so try that first."""
    try:
        return get_client().text.transliterate(input=text, source_language_code="en-IN",
                                               target_language_code=lang).transliterated_text
    except Exception:  # noqa: BLE001  (method/endpoint not available -> translate instead)
        return translate(text, lang, source="en-IN")


def run(langs: list[str], limit: int | None) -> None:
    with psycopg.connect(get_settings().database_url) as conn, conn.cursor() as cur:
        for lang in langs:
            cur.execute("select f.id, f.name from foods f where not exists (select 1 from food_aliases a where "
                        "a.food_id=f.id and a.language_code=%s and a.kind='transliterated') order by f.name "
                        + (f"limit {int(limit)}" if limit else ""), (lang,))
            foods = cur.fetchall()
            print(f"{lang}: {len(foods)} foods")
            for i in range(0, len(foods), BATCH):
                chunk = foods[i:i + BATCH]
                text = "\n".join(f"{j + 1}. {name}" for j, (_, name) in enumerate(chunk))
                try:
                    out = transliterate(text, lang).splitlines()
                except Exception as e:  # noqa: BLE001
                    print("  batch failed:", e)
                    continue
                parsed = {}
                for line in out:
                    head, _, rest = line.partition(".")
                    if head.strip().isdigit() and rest.strip():
                        parsed[int(head.strip()) - 1] = rest.strip()
                for j, (fid, _) in enumerate(chunk):
                    alias = parsed.get(j)
                    if alias and norm(alias):
                        cur.execute("insert into food_aliases (food_id, alias, alias_norm, language_code, kind) "
                                    "values (%s,%s,%s,%s,'transliterated')", (fid, alias, norm(alias), lang))
                conn.commit()
                print(f"  {min(i + BATCH, len(foods))}/{len(foods)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--langs", default="ta-IN,hi-IN,kn-IN")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    run([x.strip() for x in a.langs.split(",") if x.strip()], a.limit)
