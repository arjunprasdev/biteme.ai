from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core.auth import CurrentUser, current_user
from app.core.config import get_settings
from app.core.errors import NotFound, ValidationProblem
from app.db.repos import scans
from app.workers import runner

router = APIRouter(prefix="/menu-scans", tags=["menu"])


class ScanCreate(BaseModel):
    channel: str = Field("ui", pattern="^(ui|voice)$")
    voice_session_id: str | None = None
    restaurant_name: str | None = None
    language_hint: str | None = "en-IN"
    image_count: int = Field(ge=1, le=6)


class ImageRef(BaseModel):
    path: str
    sha256: str
    language_hint: str | None = None


class ScanStart(BaseModel):
    images: list[ImageRef]


@router.post("")
def create(body: ScanCreate, u: CurrentUser = Depends(current_user)):
    s = scans.create_scan(u.id, body.channel, body.voice_session_id, body.restaurant_name, body.language_hint)
    sid = str(s["id"])
    return {"scan_id": sid, "bucket": get_settings().menu_bucket,
            "upload_paths": [f"{u.id}/{sid}/{i}.jpg" for i in range(1, body.image_count + 1)]}


@router.post("/{scan_id}/start", status_code=202)
async def start(scan_id: str, body: ScanStart, u: CurrentUser = Depends(current_user)):
    s = scans.get_scan(u.id, scan_id)
    if not s:
        raise NotFound()
    if not body.images or len(body.images) > get_settings().max_menu_images:
        raise ValidationProblem("send 1 to 6 images")
    if any(not im.path.startswith(f"{u.id}/{scan_id}/") for im in body.images):
        raise ValidationProblem("image path outside your scan folder")
    scans.add_images(scan_id, [im.model_dump() for im in body.images])
    scans.set_status(scan_id, "queued", 5)
    runner.submit_scan(scan_id, u.id)
    return {"status": "queued"}


@router.get("/{scan_id}")
def status(scan_id: str, u: CurrentUser = Depends(current_user)):
    s = scans.get_scan(u.id, scan_id)
    if not s:
        raise NotFound()
    return {"status": s["status"], "progress": s["progress"], "error": s["error"],
            "recommendation_session_id": s["recommendation_session_id"] and str(s["recommendation_session_id"])}
