"""One endpoint per provider so each API can be poked from Swagger (/docs) or the frontend."""
import base64

from fastapi import APIRouter, File, Form, UploadFile

from app.core.jsonutil import to_plain
from app.providers import decisions, docai, llm, stt, translate, tts

router = APIRouter(prefix="/debug", tags=["debug"])


@router.post("/stt")
async def dbg_stt(audio: UploadFile = File(...), mode: str = Form("transcribe"),
                  keyterms: str = Form("")):
    t = stt.transcribe(await audio.read(), filename=audio.filename or "a.webm",
                       content_type=audio.content_type or "audio/webm", mode=mode,
                       keyterms=[k.strip() for k in keyterms.split(",") if k.strip()])
    return t.__dict__


@router.post("/tts")
def dbg_tts(text: str = Form(...), language_code: str = Form("hi-IN"),
            speaker: str | None = Form(None), use_beta: bool = Form(False)):
    s = tts.synthesize(text, language_code, speaker=speaker, use_beta=use_beta)
    return {"model": s.model, "speaker": s.speaker, "language_code": s.language_code,
            "audio_b64": base64.b64encode(s.audio).decode()}


@router.post("/chat")
def dbg_chat(prompt: str = Form(...)):
    return {"reply": llm.chat_text("Answer briefly.", prompt)}


@router.post("/translate")
def dbg_translate(text: str = Form(...), target: str = Form("ta-IN"), source: str = Form("auto")):
    return translate.translate(text, target, source=source).__dict__


@router.post("/decide")
def dbg_decide(state: str = Form(...), question: str = Form(...)):
    return decisions.decide(state, {"q": decisions.yes_no(question)})


@router.post("/docai")
async def dbg_docai(image: UploadFile = File(...), language: str = Form("en-IN")):
    p = docai.parse_image(await image.read(), filename=image.filename or "menu.jpg",
                          content_type=image.content_type or "image/jpeg", language=language)
    return {"status": p.status, "job_id": p.job_id, "text": p.text, "raw": to_plain(p.raw)}
