"""`menu_review` task: pages → user review/edit (waiting_user) → match nutrition → rank (B3, rebuilt in B5).

Reader is fixed at task start (`input.reader`, so the step list never changes across restarts):

  reader = "extract" (B5, Document AI):
      prepare_pages        read each photo (services["image_store"]), sha256, optional classify hook, cache
                           lookup (menu_extract_cache), then submit ONE Extract job per uncached page in
                           parallel with Idempotency-Key "{task_id}:{page_no}". The {page_no: job} map is saved
                           with set_external_ref after every submit (committed immediately), so a restarted worker
                           re-attaches to the same jobs instead of resubmitting.
      [fast_read]          optional Gemma fast path (input.fast_path): provisional card only; replaced by Extract.
      extract_page_N       optional, one per page: set_external_ref(job_id) BEFORE polling, poll until terminal,
                           normalise, cache. Job failed/rejected or no job → OCR fallback (services["menu_reader"])
                           or the page fails alone. Still running at the step deadline → RetryableStepError (the
                           task is re-queued and re-attaches). Each finished page emits a provisional
                           `menu_items_review` card (pages done/failed/pending + items so far).
  reader = "ocr" (B3 path; also used when Document AI is not configured):
      read_page_N          services["menu_reader"].read_page(path) — the v1 OCR hook.
  text menus:
      read_text            TextMenuReader (or menu_reader.read_text).
  then always:
      review               waiting_user with the final card; seeds menu_items. Resume key `edits` (verify_menu).
                           Edits are applied to menu_items (user_edited) — `verify_menu {draft: true}` saves
                           edits without finishing, so they survive a reload.
      match                resolver per item; printed kcal → provenance `declared` citing a `menu` source row.
      rank                 ranking v3 (services["menu_ranker"] or app.services.reco.service.menu_ranker).
                           menu_scans.status = done, or partially_done when a page failed.
Statuses: queued → classifying? → extracting | reading → reviewing → matching → ranking → done | partially_done | failed.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor

from pydantic import TypeAdapter, ValidationError

from app.actions.handlers.common import resolver, user_region_key
from app.domain.contracts import EventType, MenuItemReview, MenuItemsReviewCard
from app.providers.resilience import guarded
from app.providers.sarvam_docai import OK_STATES, SCHEMA_VERSION, DocAIRejected
from app.services.menu import cache as xcache
from app.services.menu import items as mitems
from app.services.menu.extract import normalize_extract
from app.tasks.runner import PermanentStepError, RetryableStepError, StepDef, TaskDef, WaitForUser, register_task

_ITEMS = TypeAdapter(list[MenuItemReview])
MAX_PAGES = 8
MAX_ITEMS = 150
PAGE_WAIT_S = float(os.environ.get("BITEME_DOCAI_PAGE_WAIT_SECONDS", "90"))
_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="menu")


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


# ---------------------------------------------------------------- OCR / text (B3 path)
def _read_page_step(page_no: int, path: str):
    def fn(ctx):
        _scan_status(ctx, "reading")
        items = guarded("menu_ocr", _reader(ctx).read_page, path)
        return {"page_no": page_no, "items": [{**i, "page_no": page_no} for i in items][:MAX_ITEMS], "via": "ocr"}
    return StepDef(f"read_page_{page_no}", fn, key=lambda inp, p=path: {"path": p}, optional=True)


def _read_text(ctx):
    _scan_status(ctx, "reading")
    items = _reader(ctx).read_text(ctx.input["text"])
    return {"page_no": 1, "items": [{**i, "page_no": 1} for i in items][:MAX_ITEMS], "via": "text"}


# ---------------------------------------------------------------- Extract path (B5)
def _prior_ref(ctx) -> dict:
    r = ctx.conn.execute("select external_ref from public.ai_task_steps where task_id = %s and step_no = %s",
                         (ctx.task_id, ctx.step_no)).fetchone()
    try:
        return json.loads(r["external_ref"]) if r and r["external_ref"] else {}
    except (TypeError, ValueError):
        return {}


def _prepare(ctx) -> dict:
    """Read + hash + (classify) + cache lookup + submit one Extract job per uncached page, in parallel."""
    docai, store = ctx.services.get("docai"), ctx.services.get("image_store")
    classifier = ctx.services.get("menu_classifier") if ctx.input.get("classify") else None
    _scan_status(ctx, "classifying" if classifier else "extracting")
    pages = ctx.input["pages"]
    prior = _prior_ref(ctx)                            # {page_no: {job_id, sha256}} from a crashed attempt
    mode = getattr(docai, "mode", "basic")

    def load(p):
        if store is None:
            return p, None, {"code": "storage_not_configured", "message": "no image store"}
        try:
            data = store.read(p["path"])
            return p, data, None
        except Exception as e:                          # noqa: BLE001 — per-page isolation
            return p, None, {"code": "image_unavailable", "message": str(e)[:200]}

    loaded = list(_pool.map(load, pages))
    out: dict[int, dict] = {}
    to_submit = []
    for p, data, err in loaded:
        n = p["page_no"]
        e = {"page_no": n, "path": p["path"]}
        if err:
            out[n] = {**e, "error": err}
            continue
        sha = hashlib.sha256(data).hexdigest()
        e["sha256"] = sha
        if classifier is not None:
            try:
                verdict = classifier(data)
            except Exception:                           # noqa: BLE001 — classify is only a gate
                verdict = {"is_menu": True}
            if verdict.get("is_menu") is False:
                out[n] = {**e, "not_menu": True, "label": verdict.get("label")}
                continue
        cached = xcache.get(ctx.conn, sha, SCHEMA_VERSION, mode)
        if cached is not None:
            out[n] = {**e, "cached": [{**i, "page_no": n} for i in cached]}
        elif str(n) in prior and prior[str(n)].get("sha256") == sha:
            out[n] = {**e, "job_id": prior[str(n)]["job_id"]}          # re-attach after a crash
        elif docai is None:
            out[n] = {**e, "error": {"code": "docai_not_configured", "message": "Document AI not configured"}}
        else:
            to_submit.append((e, data))
    if to_submit:
        _scan_status(ctx, "extracting")

        def submit(item):
            e, data = item
            name = e["path"].rsplit("/", 1)[-1] or f"page_{e['page_no']}.jpg"
            try:
                return e, docai.submit_extract(data, name, f"{ctx.task_id}:{e['page_no']}"), None
            except DocAIRejected as x:
                return e, None, {"code": "extract_rejected", "message": str(x)[:200]}
            except Exception as x:                      # noqa: BLE001 — provider down: page falls back / retries
                return e, None, {"code": "extract_submit_failed", "message": str(x)[:200], "retryable": True}
        for e, job, err in _pool.map(submit, to_submit):
            out[e["page_no"]] = {**e, "error": err} if err else {**e, "job_id": job}
            if job:
                prior[str(e["page_no"])] = {"job_id": job, "sha256": e["sha256"]}
                ctx.set_external_ref(json.dumps(prior))     # committed now: a restart re-attaches
    return {"pages": [out[p["page_no"]] for p in pages], "mode": mode}


def _fallback(ctx, n: int, path: str, why: dict) -> tuple[list[dict], str]:
    reader = ctx.services.get("menu_reader")
    if reader is None:
        raise PermanentStepError(why.get("code", "unreadable"), why.get("message", "page could not be read"))
    items = guarded("menu_ocr", reader.read_page, path)
    return [{**i, "page_no": n} for i in items], "ocr"


def _page_card(ctx, current: int | None = None, current_out: dict | None = None, provisional: bool = True) -> dict:
    pages, items = [], []
    errs = _step_errors(ctx)
    for p in ctx.input.get("pages") or [{"page_no": 1}]:
        n = p["page_no"]
        name = next((k for k in (f"extract_page_{n}", f"read_page_{n}", "read_text") if k in ctx.outputs), None)
        out = current_out if n == current else (ctx.outputs.get(name) if name else None)
        if n == current or (name and out is not None):
            st = "not_menu" if out.get("not_menu") else "done"
            pages.append({"page_no": n, "status": st})
            items.extend(out.get("items") or [])
        elif name:
            pages.append({"page_no": n, "status": "failed", "error": errs.get(name, "unreadable")})
        else:
            pages.append({"page_no": n, "status": "pending"})
    return MenuItemsReviewCard(scan_id=ctx.input["scan_id"], pages=pages, items=_ITEMS.validate_python(items),
                               provisional=provisional).model_dump(mode="json")


def _step_errors(ctx) -> dict[str, str]:
    rows = ctx.conn.execute("""select name, error from public.ai_task_steps where task_id = %s
                                 and status in ('failed','skipped')""", (ctx.task_id,)).fetchall()
    return {r["name"]: (r["error"] or {}).get("code", "unreadable") for r in rows}


def _extract_step(n: int, path: str):
    def fn(ctx):
        info = next(p for p in ctx.outputs["prepare_pages"]["pages"] if p["page_no"] == n)
        docai = ctx.services.get("docai")
        if info.get("not_menu"):
            out = {"page_no": n, "items": [], "via": "classify", "not_menu": True}
        elif info.get("cached") is not None:
            out = {"page_no": n, "items": info["cached"][:MAX_ITEMS], "via": "cache"}
        else:
            job, why = info.get("job_id"), info.get("error")
            if job is None and why and why.get("retryable") and docai is not None:
                job, why = _resubmit(ctx, info)             # submit failed transiently in prepare_pages
            if job and docai is not None:
                ctx.set_external_ref(job)                   # before polling: a restarted worker re-attaches
                st = docai.wait(job, PAGE_WAIT_S)
                if st in OK_STATES:
                    items = normalize_extract(docai.results(job), n, MAX_ITEMS)
                    if items and info.get("sha256"):
                        xcache.put(ctx.conn, info["sha256"], SCHEMA_VERSION, ctx.outputs["prepare_pages"]["mode"],
                                   items, job)
                    out = {"page_no": n, "items": items, "via": "extract", "job_id": job, "job_status": st}
                elif st in ("failed", "rejected"):
                    items, via = _fallback(ctx, n, path, {"code": f"extract_{st}", "message": f"Extract job {st}"})
                    out = {"page_no": n, "items": items[:MAX_ITEMS], "via": via, "job_id": job}
                else:
                    raise RetryableStepError(f"Extract job {job} still '{st}' after {PAGE_WAIT_S:.0f}s")
            else:
                items, via = _fallback(ctx, n, path, why or {"code": "unreadable",
                                                             "message": "page could not be read"})
                out = {"page_no": n, "items": items[:MAX_ITEMS], "via": via}
        _validate(out["items"])
        ctx.emit(EventType.card, {"card": _page_card(ctx, n, out)})     # page streams as soon as it is done
        return out
    return StepDef(f"extract_page_{n}", fn, key=lambda inp, p=path: {"path": p}, optional=True)


def _resubmit(ctx, info: dict) -> tuple[str | None, dict | None]:
    """Same Idempotency-Key as prepare_pages, so Document AI never runs the page twice. A provider error here
    propagates (retryable → the task is re-queued); a rejection falls back like a failed job."""
    store = ctx.services.get("image_store")
    data = store.read(info["path"])
    name = info["path"].rsplit("/", 1)[-1] or f"page_{info['page_no']}.jpg"
    try:
        return ctx.services["docai"].submit_extract(data, name, f"{ctx.task_id}:{info['page_no']}"), None
    except DocAIRejected as x:
        return None, {"code": "extract_rejected", "message": str(x)[:200]}


def _fast_read(ctx):
    """Optional Gemma fast path: provisional items for uncached pages; never used as the final list."""
    fast, store = ctx.services.get("menu_fast_reader"), ctx.services.get("image_store")
    if fast is None or store is None:
        return {"skipped": True}
    todo = [p for p in ctx.outputs["prepare_pages"]["pages"] if p.get("job_id")]

    def one(p):
        try:
            return [{**i, "page_no": p["page_no"], "low_confidence_fields": ["name", "price"]}
                    for i in fast.read_page(store.read(p["path"]))]
        except Exception:                               # noqa: BLE001 — fast path is best-effort
            return []
    items = [i for lst in _pool.map(one, todo) for i in lst][:MAX_ITEMS]
    if items:
        pages = [{"page_no": p["page_no"], "status": "pending"} for p in ctx.input["pages"]]
        card = MenuItemsReviewCard(scan_id=ctx.input["scan_id"], pages=pages, items=_ITEMS.validate_python(items),
                                   provisional=True).model_dump(mode="json")
        ctx.emit_live(EventType.card, {"card": card, "provisional": True, "source": "fast_path"})
    return {"items": len(items)}


def _validate(items):
    try:
        _ITEMS.validate_python(items)
    except ValidationError as e:
        raise PermanentStepError("bad_reader_output", str(e)[:300]) from None


# ---------------------------------------------------------------- review / match / rank
def _pages(ctx) -> tuple[list[dict], list[dict]]:
    errs = _step_errors(ctx)
    pages, items = [], []
    for name, out in ctx.outputs.items():
        if not (name.startswith("read_") or name.startswith("extract_page_")):
            continue
        if out is None:
            pages.append({"page_no": int(name.rsplit("_", 1)[1]), "status": "failed",
                          "error": errs.get(name, "unreadable")})
        else:
            pages.append({"page_no": out["page_no"], "status": "not_menu" if out.get("not_menu") else "done"})
            items.extend(out["items"])
    return pages, items


def _review(ctx):
    edits = ctx.input.get("edits")
    scan = ctx.input["scan_id"]
    if edits is None:
        pages, items = _pages(ctx)
        try:
            _ITEMS.validate_python(items)
        except ValidationError as e:
            raise PermanentStepError("bad_reader_output", str(e)[:300]) from None
        items = mitems.seed_from_review(ctx.conn, ctx.user_id, scan, items)
        _scan_status(ctx, "reviewing")         # committed with the waiting_user checkpoint
        card = MenuItemsReviewCard(scan_id=scan, pages=pages, items=_ITEMS.validate_python(items)).model_dump(mode="json")
        raise WaitForUser("review_menu_items", card=card, output={"pages": pages, "items_read": len(items)})
    try:
        reviewed = [i.model_dump(mode="json") for i in _ITEMS.validate_python(edits)]
    except ValidationError as e:
        raise PermanentStepError("invalid_edits", str(e)[:300]) from None
    if not reviewed:
        raise PermanentStepError("empty_menu", "no items to match")
    pages, _ = _pages(ctx)
    return {"items": mitems.apply_edits(ctx.conn, ctx.user_id, scan, reviewed[:MAX_ITEMS]), "pages": pages}


def _match(ctx):
    _scan_status(ctx, "matching")
    r = resolver(ctx.services, ctx.conn)
    region = user_region_key(ctx.conn, ctx.user_id)
    place = ctx.input.get("restaurant_name")
    src_id = None
    out = []
    for it in ctx.outputs["review"]["items"]:
        declared = None
        if it.get("declared_kcal") is not None:
            if src_id is None:
                src_id = mitems.menu_source_id(ctx.conn, place, region)
            declared = {"kcal": it["declared_kcal"],
                        "source": {"source_id": src_id, "title": f"Menu: {place}" if place else "Printed menu (scan)",
                                   "attribution": "Printed on the menu"}}
        res = r.resolve(it["name"], None, place, region, declared=declared)
        mitems.record_match(ctx.conn, ctx.user_id, it.get("menu_item_id"), res)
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
    failed = any(p["status"] == "failed" for p in (ctx.outputs["review"].get("pages") or []))
    _scan_status(ctx, "partially_done" if failed else "done", completed_at=_now(ctx))
    return out


def _now(ctx):
    return ctx.conn.execute("select now() as n").fetchone()["n"]


def _steps(inp: dict) -> list[StepDef]:
    pages = (inp.get("pages") or [])[:MAX_PAGES]
    if pages and inp.get("reader") == "extract":
        reads = [StepDef("prepare_pages", _prepare, key=lambda i: {"pages": i.get("pages")})]
        if inp.get("fast_path"):
            reads.append(StepDef("fast_read", _fast_read, key=lambda i: None, optional=True))
        reads += [_extract_step(p["page_no"], p["path"]) for p in pages]
    elif pages:
        reads = [_read_page_step(p["page_no"], p["path"]) for p in pages]
    else:
        reads = [StepDef("read_text", _read_text, key=lambda i: {"text": i.get("text")})]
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
