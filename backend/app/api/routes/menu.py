from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel, Field

from app.api.deps import UserId, repos_dep, sarvam_dep
from app.core.config import get_settings
from app.core.errors import AppError, NotFound
from app.domain.models import Envelope
from app.providers.storage import upload_menu_image
from app.services.habit.context import build_context
from app.services.menu.pipeline import clean_item, items_to_candidates, process_scan, structure_menu
from app.services.nutrition.matcher import best_match
from app.services.recommendation.service import recommend_and_persist
from app.workers.scheduler import jobs

router = APIRouter(tags=["menu"])
MAX_BYTES = 8 * 1024 * 1024


@router.post("/menu-scans", status_code=202)
async def create_scan(files: list[UploadFile] = File(default=[]), menu_text: str | None = Form(default=None),
                      restaurant_name: str | None = Form(default=None), slot: str | None = Form(default=None),
                      user_id: str = UserId, repos=Depends(repos_dep), sarvam=Depends(sarvam_dep)):
    s = get_settings()
    if not files and not (menu_text and menu_text.strip()):
        raise AppError("Add at least one menu photo or paste the menu text.")
    if len(files) > s.max_menu_images:
        raise AppError(f"Up to {s.max_menu_images} photos per scan.")
    images = []
    for f in files:
        b = await f.read()
        if len(b) > MAX_BYTES:
            raise AppError(f"{f.filename} is larger than 8 MB.")
        if not (f.content_type or "").startswith(("image/", "application/pdf")):
            raise AppError(f"{f.filename} is not an image.")
        images.append((b, f.content_type or "image/jpeg", f.filename or "menu.jpg"))
    scan_id = await repos.menus.create_scan(user_id, image_paths=[], raw_text=None, slot=slot,
                                            restaurant_name=restaurant_name)
    paths = [p for i, (b, m, _) in enumerate(images) if (p := await upload_menu_image(user_id, scan_id, i, b, m))]
    if paths:
        await repos.menus.update_scan(scan_id, image_paths=paths)
    jobs.spawn(process_scan(repos, sarvam, user_id=user_id, scan_id=scan_id, images=images, menu_text=menu_text,
                            restaurant_name=restaurant_name, slot=slot))
    return {"scan_id": scan_id, "status": "queued"}


@router.get("/menu-scans/{scan_id}")
async def get_scan(scan_id: str, user_id: str = UserId, repos=Depends(repos_dep)):
    scan = await repos.menus.get_scan(user_id, scan_id)
    if not scan:
        raise NotFound("Scan not found")
    env = None
    if scan["status"] == "done" and scan.get("session_id"):
        sess = await repos.recos.get_session(user_id, scan["session_id"])
        env = sess and sess.get("envelope")
    return {**scan, "envelope": env}


class MenuLine(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    price: float | None = Field(default=None, ge=0)
    declared_kcal: float | None = Field(default=None, ge=20, le=3000)
    description: str | None = Field(default=None, max_length=1000)
    section: str | None = Field(default=None, max_length=150)
    matched: bool = False


class MenuReview(BaseModel):
    items: list[MenuLine] = Field(min_length=1, max_length=80)


class VerifiedMenu(MenuReview):
    restaurant_name: str = Field(default="", max_length=150)


@router.post("/menu-review", response_model=MenuReview)
async def review(files: list[UploadFile] = File(default=[]), menu_text: str = Form(default="", max_length=18000),
                 user_id: str = UserId, repos=Depends(repos_dep), sarvam=Depends(sarvam_dep)):
    if len(files) > min(5, get_settings().max_menu_images):
        raise AppError("Add up to five menu pages.")
    parts = []
    for file in files:
        data = await file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES or not (file.content_type or "").startswith("image/"):
            raise AppError("Choose an image under 8 MB.")
        parts.append(await sarvam.doc_parse(data, filename=file.filename or "menu.jpg", mime=file.content_type))
    raw = "\n".join([p for p in parts if p] + [menu_text]).strip()
    if not raw:
        raise AppError("Add a menu photo or type the dishes.")
    _, items = await structure_menu(sarvam, raw)
    if not items and not files:
        items = [{"name": line.strip()[:120]} for line in menu_text.splitlines() if line.strip()][:80]
    if not items:
        raise AppError("No dishes were readable. Try typing their names.")
    lines = []
    for item in items:
        line = MenuLine(**clean_item(item))
        match = await best_match(repos, line.name)
        line.matched = bool(match and match.score >= 0.8)
        lines.append(line)
    return MenuReview(items=lines)


@router.post("/verified-menu", response_model=Envelope)
async def verified(body: VerifiedMenu, user_id: str = UserId, repos=Depends(repos_dep), sarvam=Depends(sarvam_dep)):
    pairs = await items_to_candidates(repos, sarvam, [item.model_dump() for item in body.items])
    candidates = [candidate for _, candidate in pairs if candidate]
    if not candidates:
        raise AppError("We couldn't match these dishes. Check the names or try another menu.")
    ctx = await build_context(repos, user_id)
    return await recommend_and_persist(repos, ctx, kind="restaurant", candidates=candidates,
                                       input_={"restaurant_name": body.restaurant_name, "items": body.model_dump()["items"]},
                                       headline="Your menu picks")
