"""Local-only Playwright fixture. No external providers, database or auth credentials."""
import io
import wave
from types import SimpleNamespace

import uvicorn

from app.api.deps import sarvam_dep, sarvam_optional
from app.core.auth import current_user_id
from app.main import create_app
from tests.fakes import fake_repos


class SpeechAndMenuFixture:
    async def stt(self, audio, *, filename, mime, language_code):
        assert (filename, mime) == ("turn.wav", "audio/wav")
        with wave.open(io.BytesIO(audio), "rb") as wav:
            assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (16000, 1, 2)
            samples = wav.readframes(wav.getnframes())
            assert any(samples) and len(samples) == 2 * wav.getnframes()
        return SimpleNamespace(transcript="I had two idli", language_code="en-IN")

    async def doc_parse(self, *args, **kwargs):
        return "Rajma 120\nChapati 25\nDal Tadka 140"

    async def chat_json(self, *args, **kwargs):
        raise ValueError("Use deterministic parser in tests")


def fixture_app():
    app = create_app(with_lifespan=False)
    from fastapi.middleware.cors import CORSMiddleware
    app.add_middleware(CORSMiddleware, allow_origins=["http://127.0.0.1:4176"], allow_methods=["*"], allow_headers=["*"])
    app.state.repos = fake_repos()
    app.dependency_overrides[current_user_id] = lambda: "22222222-2222-2222-2222-222222222222"
    app.dependency_overrides[sarvam_dep] = SpeechAndMenuFixture
    app.dependency_overrides[sarvam_optional] = lambda: None
    return app


if __name__ == "__main__":
    uvicorn.run(fixture_app(), host="127.0.0.1", port=8873)
