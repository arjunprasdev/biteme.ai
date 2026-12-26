from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, UploadFile

from app.api.deps import UserId, repos_dep, sarvam_dep
from app.core.config import get_settings
from app.core.errors import AppError, NotFound
from app.providers.storage import upload_menu_image
from app.services.menu.pipeline import process_scan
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
