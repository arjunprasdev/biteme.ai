from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from app.providers.stt import transcribe
from app.core.errors import ProviderError, ValidationProblem

app = FastAPI(title="BiteMe.ai Voice Preview")

# Allow requests from the local React frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173"
    ],
    allow_methods=["*"],
    allow_headers=["*"]
)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/voice/transcribe")
def transcribe_voice(audio: UploadFile = File(...)):

    audio_bytes = audio.file.read()

    if not audio_bytes:
        raise HTTPException(
            status_code=400,
            detail="Empty audio recording"
        )

    try:
        result = transcribe(
            audio_bytes,
            filename=audio.filename or "audio.webm",
            content_type=(
                audio.content_type or "audio/webm"
            ).split(";")[0],
            mode="transcribe"
        )

        return {
            "transcript": result.text,
            "language_code": result.language_code
        }

    except ValidationProblem as e:
        raise HTTPException(
            status_code=422,
            detail=str(e)
        )

    except ProviderError:
        raise HTTPException(
            status_code=502,
            detail="Sarvam speech recognition failed"
        )
