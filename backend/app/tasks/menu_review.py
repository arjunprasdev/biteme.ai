"""`menu_review` task (B3): read pages -> user review/edit (waiting_user) -> match nutrition -> rank.

Each page is its own checkpointed step, so a crash after page 2 of 3 resumes at page 3. The review step
parks the task; `verify_menu` resumes it with the edited list (resume key `edits`). Changing `edits`
changes the review hash, so match/rank re-run while page reads are skipped.

Services (injected via the runner's `services`):
  menu_reader: object with read_page(path) -> list[dict] and read_text(text) -> list[dict]
               (dict keys = MenuItemReview fields except page_no). MERGE: wrap the current v1 OCR path
               (`POST /api/menu-review` reader). Document AI Extract replaces it in B5.
  menu_ranker: callable(conn, user_id, items, task_input) -> {"items", "ranked", "card"?, "session_id"?}.
               Default (B4): app.services.reco.service.menu_ranker — ranking v3 over the reviewed items.
  resolver_factory: conn -> NutritionResolver (default: B2 resolver).
"""
from __future__ import annotations

import re

from pydantic import TypeAdapter, ValidationError

from app.actions.handlers.common import resolver, user_region_key
from app.domain.contracts import MenuItemReview, MenuItemsReviewCard
from app.providers.resilience import guarded
from app.tasks.runner import PermanentStepError, StepDef, TaskDef, WaitForUser, register_task

_ITEMS = TypeAdapter(list[MenuItemReview])
MAX_PAGES = 8
MAX_ITEMS = 150


class TextMenuReader:
    """Pasted/typed menus: one item per line, optional price and '(450 kcal)'. Pages need OCR."""
    _LINE = re.compile(r"^(?P<name>.+?)(?:\s*\((?P<kcal>\d{2,4})\s*kcal\))?(?:\s*[.\-–:·]*\s*(?:₹|rs\.?|inr)?\s*"
                       r"(?P<price>\d{1,5}(?:\.\d{1,2})?))?\s*$", re.I)

    def read_text(self, text: str) -> list[dict]:
        out = []
        for line in text.splitlines():
            s = line.strip()
            if len(s) < 2:
                continue
            m = self._LINE.match(s)
            name = (m["name"] if m else s).strip(" .-–:·")
            if not name or name.isdigit():
                continue
            out.append({"name": name, "price": float(m["price"]) if m and m["price"] else None,
                        "currency": "INR" if m and m["price"] else None,
                        "declared_kcal": float(m["kcal"]) if m and m["kcal"] else None,
                        "confidence": {"name": 0.9}})
        return out

    def read_page(self, path: str) -> list[dict]:
        raise PermanentStepError("ocr_not_configured", "menu OCR reader not wired (MERGE: v1 OCR path)")


def _reader(ctx):
    return ctx.services.get("menu_reader") or TextMenuReader()


def _scan_status(ctx, status: str, **extra) -> None:
    sets = ", ".join(["status = %s"] + [f"{k} = %s" for k in extra])
    ctx.conn.execute(f"update public.menu_scans set {sets} where id = %s and user_id = %s",
                     (status, *extra.values(), ctx.input["scan_id"], ctx.user_id))


def _read_page_step(page_no: int, path: str):
    def fn(ctx):
        _scan_status(ctx, "reading")
        items = guarded("menu_ocr", _reader(ctx).read_page, path)
        return {"page_no": page_no, "items": [{**i, "page_no": page_no} for i in items][:MAX_ITEMS]}
    return StepDef(f"read_page_{page_no}", fn, key=lambda inp, p=path: {"path": p}, optional=True)


def _read_text(ctx):
    _scan_status(ctx, "reading")
    items = _reader(ctx).read_text(ctx.input["text"])
    return {"page_no": 1, "items": [{**i, "page_no": 1} for i in items][:MAX_ITEMS]}


def _pages(ctx) -> tuple[list[dict], list[dict]]:
    pages, items = [], []
    for name, out in ctx.outputs.items():
        if not name.startswith("read_"):
            continue
        if out is None:
            pages.append({"page_no": int(name.rsplit("_", 1)[1]), "status": "failed", "error": "unreadable"})
        else:
            pages.append({"page_no": out["page_no"], "status": "done"})
            items.extend(out["items"])
    return pages, items


def _review(ctx):
    edits = ctx.input.get("edits")
    if edits is None:
        pages, items = _pages(ctx)
        _scan_status(ctx, "reviewing")         # committed with the waiting_user checkpoint
        try:
            card = MenuItemsReviewCard(scan_id=ctx.input["scan_id"], pages=pages,
                                       items=_ITEMS.validate_python(items)).model_dump(mode="json")
        except ValidationError as e:
            raise PermanentStepError("bad_reader_output", str(e)[:300]) from None
        raise WaitForUser("review_menu_items", card=card, output={"pages": pages, "items_read": len(items)})
    try:
        reviewed = _ITEMS.validate_python(edits)
    except ValidationError as e:
        raise PermanentStepError("invalid_edits", str(e)[:300]) from None
    if not reviewed:
        raise PermanentStepError("empty_menu", "no items to match")
    return {"items": [i.model_dump(mode="json") for i in reviewed][:MAX_ITEMS]}


def _match(ctx):
    _scan_status(ctx, "matching")
    r = resolver(ctx.services, ctx.conn)
    region = user_region_key(ctx.conn, ctx.user_id)
    place = ctx.input.get("restaurant_name")
    out = []
    for it in ctx.outputs["review"]["items"]:
        declared = None
        if it.get("declared_kcal") is not None:
            declared = {"kcal": it["declared_kcal"],
                        "source": {"title": f"Menu: {place}" if place else "Printed menu (scan)"}}
        res = r.resolve(it["name"], None, place, region, declared=declared)
        out.append({**it, "nutrition": res.nutrition.model_dump(mode="json"), "rung": res.rung,
                    "food_id": res.food_id})
    return {"items": out}


def _default_ranker(services):
    """B4: restaurant ranking v3 (combos from menu items, anchor rule, verifier) — app.services.reco."""
    from app.services.reco.service import menu_ranker
    return menu_ranker(services)


def _rank(ctx):
    _scan_status(ctx, "ranking")
    ranker = ctx.services.get("menu_ranker") or _default_ranker(ctx.services)
    out = ranker(ctx.conn, ctx.user_id, ctx.outputs["match"]["items"], ctx.input)
    _scan_status(ctx, "done", completed_at=_now(ctx))
    return out


def _now(ctx):
    return ctx.conn.execute("select now() as n").fetchone()["n"]


def _steps(inp: dict) -> list[StepDef]:
    pages = inp.get("pages") or []
    reads = ([_read_page_step(p["page_no"], p["path"]) for p in pages[:MAX_PAGES]] if pages
             else [StepDef("read_text", _read_text, key=lambda i: {"text": i.get("text")})])
    return reads + [
        StepDef("review", _review, key=lambda i: {"edits": i.get("edits")}),
        StepDef("match", _match, key=lambda i: {"place": i.get("restaurant_name")}),
        StepDef("rank", _rank, key=lambda i: None),
    ]


def _on_failed(conn, task: dict, err: dict) -> None:
    conn.execute("update public.menu_scans set status = 'failed', error = %s where id = %s and user_id = %s",
                 (err.get("code"), task["input"]["scan_id"], task["user_id"]))


register_task(TaskDef(
    kind="menu_review", steps=_steps, max_attempts=4, resume_keys=frozenset({"edits"}), on_failed=_on_failed,
    finish=lambda inp, out: {"scan_id": inp["scan_id"], **(out.get("rank") or {})},
))
