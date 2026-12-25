import base64

from fastapi import APIRouter, Depends, File, Form, UploadFile

from app.api.deps import device_id
from app.schemas.models import Dish, DishRecommendation, Profile
from app.services import menu, orchestrator, scoring, store, waiter

router = APIRouter(prefix="/api")


@router.get("/profile", response_model=Profile)
def get_profile(dev: str = Depends(device_id)):
    return store.get_profile(dev)


@router.put("/profile", response_model=Profile)
def put_profile(p: Profile, dev: str = Depends(device_id)):
    return store.save_profile(dev, p)


@router.post("/menu/text", response_model=list[DishRecommendation])
def menu_text(session_id: str = Form(...), menu_text: str = Form(...), dev: str = Depends(device_id)):
    dishes = menu.from_text(menu_text)
    return _store_and_rank(session_id, dev, dishes)


@router.post("/menu/image", response_model=list[DishRecommendation])
async def menu_image(session_id: str = Form(...), language: str = Form("en-IN"),
                     image: UploadFile = File(...), dev: str = Depends(device_id)):
    data = await image.read()
    dishes, _ = menu.from_image(data, image.filename or "menu.jpg",
                                image.content_type or "image/jpeg", language)
    return _store_and_rank(session_id, dev, dishes)


def _store_and_rank(session_id: str, dev: str, dishes: list[Dish]):
    s = store.get_session(session_id)
    s["dishes"] = [x.model_dump() for x in dishes]
    s["state"] = "RECOMMEND"
    store.save_session(session_id, dev, s)
    return scoring.rank(dishes, store.get_profile(dev), store.day_totals(dev))


@router.post("/voice/turn")
async def voice_turn(session_id: str = Form(...), audio: UploadFile = File(...),
                     speak: bool = Form(True), dev: str = Depends(device_id)):
    data = await audio.read()
    return orchestrator.handle_turn(data, audio.content_type or "audio/webm", dev, session_id, speak)


@router.post("/waiter/speak")
def waiter_speak(text: str = Form(...), waiter_language: str = Form(...)):
    return waiter.speak_to_waiter(text, waiter_language)


@router.post("/waiter/listen")
async def waiter_listen(user_language: str = Form("en-IN"), audio: UploadFile = File(...)):
    return waiter.hear_waiter(await audio.read(), user_language, audio.content_type or "audio/webm")


@router.get("/day")
def day(dev: str = Depends(device_id)):
    return store.day_totals(dev)
