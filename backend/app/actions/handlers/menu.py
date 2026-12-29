"""Menu actions: start_menu_review (creates the durable task) and verify_menu (resumes it with edits)."""
from __future__ import annotations

from uuid import UUID

from pydantic import Field, model_validator

from app.actions.registry import ActionArgs, ActionError, ActionResult, Conflict, NotFound, action
from app.db.repos.tasks import TaskRepo
from app.domain.contracts import MenuItemReview, MenuItemsReviewCard
from app.domain.vocab import Slot
from app.tasks.menu_review import MAX_PAGES
from app.tasks.runner import TaskRunner, resume_task


class Forbidden(ActionError):
    status, code = 403, "forbidden"


def _path_in_user_folder(user_id, path: str) -> bool:
    """Default ownership rule: the user's id is a folder in the storage path (e.g. '<uid>/scan/p1.jpg').
    MERGE: replace via services['validate_upload_path'] with v1's private-bucket path convention."""
    return str(user_id) in path.split("/")[:-1]


class StartMenuReviewArgs(ActionArgs):
    images: list[str] | None = Field(default=None, max_length=MAX_PAGES)  # storage paths of uploaded pages
    text: str | None = Field(default=None, max_length=20000)
    restaurant_name: str | None = Field(default=None, max_length=120)
    slot: Slot | None = None

    @model_validator(mode="after")
    def _one(self):
        if not self.images and not (self.text and self.text.strip()):
            raise ValueError("send menu photos or menu text")
        for p in self.images or []:
            if not p or ".." in p or p.startswith("/") or len(p) > 300:
                raise ValueError("invalid image path")
        return self


@action("start_menu_review", StartMenuReviewArgs)
def start_menu_review(ctx, a: StartMenuReviewArgs) -> ActionResult:
    """Starts (or, for a repeated Idempotency-Key, returns) the menu_review task. The worker reads pages;
    the client follows GET /api/tasks/{task_id}/events and gets a `waiting_user` event with the review card."""
    check = ctx.services.get("validate_upload_path") or _path_in_user_folder
    for p in a.images or []:
        if not check(ctx.user_id, p):
            raise Forbidden("image path does not belong to this user", code="forbidden_path")
    repo = TaskRepo(ctx.conn)
    if ctx.idempotency_key:
        prior = repo.c.execute("select * from public.ai_tasks where idempotency_key = %s",
                               (f"{ctx.user_id}:menu_review:{ctx.idempotency_key}",)).fetchone()
        if prior:
            return ActionResult(_out(prior))
    scan = ctx.conn.execute(
        """insert into public.menu_scans (user_id, status, image_paths, raw_text, restaurant_name, slot)
           values (%s, 'queued', %s, %s, %s, %s) returning id""",
        (ctx.user_id, a.images or [], a.text, a.restaurant_name, a.slot)).fetchone()
    inp = {"scan_id": str(scan["id"]), "restaurant_name": a.restaurant_name, "slot": a.slot}
    if a.images:
        inp["pages"] = [{"page_no": i, "path": p} for i, p in enumerate(a.images, start=1)]
        # B5: the reader is fixed per task so the step list is stable across restarts / config changes
        extract = ctx.services.get("docai") is not None and ctx.services.get("image_store") is not None
        inp["reader"] = "extract" if extract else "ocr"
        if extract and ctx.services.get("menu_fast_reader") is not None:
            inp["fast_path"] = True
        if extract and ctx.services.get("menu_classifier") is not None:
            inp["classify"] = True
    else:
        inp["text"] = a.text
    t = TaskRunner.start(ctx.conn, kind="menu_review", user_id=ctx.user_id, input=inp,
                         idempotency_key=ctx.idempotency_key)
    ctx.conn.commit()            # visible to the worker immediately
    return ActionResult(_out(t))


def _out(t: dict) -> dict:
    return {"task_id": str(t["id"]), "scan_id": t["input"]["scan_id"], "status": t["status"],
            "events_url": f"/api/tasks/{t['id']}/events"}


class VerifyMenuArgs(ActionArgs):
    scan_id: UUID
    items: list[MenuItemReview] = Field(min_length=1, max_length=150)
    draft: bool = False          # B5: save edits (menu_items + refreshed review card) without finishing the review


@action("verify_menu", VerifyMenuArgs)
def verify_menu(ctx, a: VerifyMenuArgs) -> ActionResult:
    t = ctx.conn.execute(
        """select * from public.ai_tasks where user_id = %s and kind = 'menu_review' and input ->> 'scan_id' = %s
            order by created_at desc limit 1""", (ctx.user_id, str(a.scan_id))).fetchone()
    if t is None:
        raise NotFound("menu scan not found")
    if t["status"] != "waiting_user":
        raise Conflict(f"menu review is {t['status']}", code="not_waiting_for_review",
                       details={"task_id": str(t["id"]), "status": t["status"]})
    edits = [i.model_dump(mode="json") for i in a.items]
    if a.draft:
        return ActionResult(_save_draft(ctx, t, str(a.scan_id), edits))
    row = resume_task(ctx.conn, t["id"], ctx.user_id, {"edits": edits})
    ctx.conn.commit()
    return ActionResult({"task_id": str(row["id"]), "scan_id": str(a.scan_id), "status": row["status"],
                         "events_url": f"/api/tasks/{row['id']}/events"})


def _save_draft(ctx, t: dict, scan_id: str, edits: list[dict]) -> dict:
    """Edits survive a reload: menu_items get the user's list now, and a fresh `waiting_user` event carries the
    updated card, so GET /api/tasks/active and SSE replay show the edited list. The task keeps waiting."""
    from app.services.menu.items import apply_edits
    items = apply_edits(ctx.conn, ctx.user_id, scan_id, edits)
    repo = TaskRepo(ctx.conn)
    last = ctx.conn.execute("""select data from public.ai_task_events where task_id = %s and type = 'waiting_user'
                                order by seq desc limit 1""", (t["id"],)).fetchone()
    pages = ((last or {}).get("data") or {}).get("card", {}).get("pages") or []
    card = MenuItemsReviewCard(scan_id=scan_id, pages=pages, items=items).model_dump(mode="json")
    repo.append_event(t["id"], "waiting_user", {"reason": "review_menu_items", "card": card, "draft_saved": True})
    ctx.conn.commit()
    return {"task_id": str(t["id"]), "scan_id": scan_id, "status": t["status"], "draft_saved": True,
            "items": len(items), "card": card}
