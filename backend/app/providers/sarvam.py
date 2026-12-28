"""Thin async client for the Sarvam REST APIs used by BiteMe.ai.

Verified against docs.sarvam.ai (Dec 2026):
  - STT  : POST /speech-to-text            model=saaras:v4, mode=transcribe|translate, REST clips <= 30 s
  - TTS  : POST /text-to-speech            model=bulbul:v4-flash (persona speakers) or bulbul:v3 (named speakers)
  - Chat : POST /v2/chat/completions       model=sarvam-105b (OpenAI-compatible)
  - Translate: POST /translate
  - Document AI parse: job based (submit -> poll -> results). The exact REST paths below are
    UNVERIFIED (docs show SDK calls); they are isolated in `doc_parse_*` settings so you can fix
    them after the first smoke test without touching callers.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import Settings, get_settings
from app.core.errors import UpstreamError

log = logging.getLogger("sarvam")

DOC_PARSE_SUBMIT = "/doc-ai/v1/job/parse"
DOC_PARSE_STATUS = "/doc-ai/v1/job/{job_id}/status"
DOC_PARSE_RESULTS = "/doc-ai/v1/job/{job_id}/results"


@dataclass
class SttResult:
    transcript: str
    language_code: str


class SarvamClient:
    def __init__(self, settings: Settings | None = None, http: httpx.AsyncClient | None = None):
        self.s = settings or get_settings()
        self._http = http

    # ---------- plumbing ----------
    @property
    def http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(base_url=self.s.sarvam_base_url, timeout=httpx.Timeout(60, connect=10))
        return self._http

    def _headers(self) -> dict[str, str]:
        if not self.s.sarvam_api_key:
            raise UpstreamError("SARVAM_API_KEY is not configured", code="sarvam_not_configured")
        return {"api-subscription-key": self.s.sarvam_api_key}

    async def _post(self, path: str, *, json_body: Any = None, files: Any = None, data: Any = None, retries: int = 2) -> httpx.Response:
        last: Exception | None = None
        for attempt in range(retries + 1):
            try:
                r = await self.http.post(path, headers=self._headers(), json=json_body, files=files, data=data)
                if r.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                    await asyncio.sleep(0.6 * (2**attempt))
                    continue
                if r.status_code >= 400:
                    raise UpstreamError(f"Sarvam {path} {r.status_code}: {r.text[:300]}")
                return r
            except httpx.HTTPError as e:
                last = e
                if attempt < retries:
                    await asyncio.sleep(0.6 * (2**attempt))
                    continue
        raise UpstreamError(f"Sarvam {path} unreachable: {last}")

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()

    # ---------- Speech to text (Saaras) ----------
    async def stt(self, audio: bytes, *, filename: str = "audio.webm", mime: str = "audio/webm",
                  language_code: str = "unknown", mode: str = "transcribe") -> SttResult:
        files = {"file": (filename, audio, mime)}
        data = {"model": self.s.sarvam_stt_model, "mode": mode, "language_code": language_code}
        r = await self._post("/speech-to-text", files=files, data=data)
        body = r.json()
        return SttResult(transcript=(body.get("transcript") or "").strip(),
                         language_code=body.get("language_code") or language_code)

    # ---------- Text to speech (Bulbul) ----------
    def _voice_for(self, lang: str) -> tuple[str, str]:
        m = self.s.tts_speaker_map
        if lang in m:
            return self.s.sarvam_tts_model, m[lang]
        if lang in ("en-IN", "hi-IN"):
            return self.s.sarvam_tts_model, self.s.sarvam_tts_speaker
        # No verified v4 persona configured for this language -> classic v3 named speaker.
        return self.s.sarvam_tts_fallback_model, self.s.sarvam_tts_fallback_speaker

    async def tts(self, text: str, *, language_code: str = "en-IN", pace: float = 1.05) -> bytes:
        model, speaker = self._voice_for(language_code)
        chunks = _chunk_text(text, 2400)
        out: list[bytes] = []
        for chunk in chunks:
            body = {"text": chunk, "target_language_code": language_code, "speaker": speaker,
                    "model": model, "pace": pace, "output_audio_codec": "mp3"}
            r = await self._post("/text-to-speech", json_body=body)
            audios = r.json().get("audios") or []
            out.extend(base64.b64decode(a) for a in audios)
        return b"".join(out)

    # ---------- Chat (Sarvam-105B) ----------
    async def chat(self, messages: list[dict], *, temperature: float = 0.3, max_tokens: int = 1200,
                   json_mode: bool = False) -> str:
        body: dict[str, Any] = {"model": self.s.sarvam_chat_model, "messages": messages,
                                "temperature": temperature, "max_tokens": max_tokens,
                                "reasoning_effort": None}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        r = await self._post("/v2/chat/completions", json_body=body)
        data = r.json()
        try:
            return data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError) as e:
            raise UpstreamError(f"Unexpected chat response: {str(data)[:200]}") from e

    async def chat_json(self, system: str, user: str, *, max_tokens: int = 1500) -> Any:
        txt = await self.chat([{"role": "system", "content": system}, {"role": "user", "content": user}],
                              temperature=0.1, max_tokens=max_tokens, json_mode=True)
        return parse_json_loose(txt)

    # ---------- Translate ----------
    async def detect_language(self, text: str) -> str:
        response = await self._post("/text-lid", json_body={"input": text[:1000]})
        language = response.json().get("language_code")
        if not language or language == "unknown":
            raise UpstreamError("I couldn’t identify the language. Could you add a few more words?")
        return language

    async def translate(self, text: str, *, source: str, target: str) -> str:
        if not text or source == target:
            return text
        body = {"input": text[:1900], "source_language_code": source, "target_language_code": target,
                "model": self.s.sarvam_translate_model}
        r = await self._post("/translate", json_body=body)
        translated = r.json().get("translated_text")
        if not translated:
            raise UpstreamError("Translation is unavailable right now. Please try again.")
        return translated

    # ---------- Document AI (menu OCR) ----------
    async def doc_parse(self, image: bytes, *, filename: str, mime: str, language: str = "en-IN",
                        timeout_s: float = 90) -> str:
        r = await self._post(DOC_PARSE_SUBMIT, files={"file": (filename, image, mime)},
                             data={"language": language, "output_format": "md"})
        job_id = r.json().get("job_id")
        if not job_id:
            raise UpstreamError(f"Document AI returned no job_id: {r.text[:200]}")
        waited = 0.0
        while waited < timeout_s:
            st = await self.http.get(DOC_PARSE_STATUS.format(job_id=job_id), headers=self._headers())
            status = (st.json().get("status") or st.json().get("job_state") or "").lower()
            if status in ("completed", "partially_completed"):
                break
            if status in ("failed", "rejected"):
                raise UpstreamError(f"Document AI job {status}")
            await asyncio.sleep(2)
            waited += 2
        else:
            raise UpstreamError("Document AI timed out")
        res = await self.http.get(DOC_PARSE_RESULTS.format(job_id=job_id), headers=self._headers())
        return _collect_text(res.json()).strip()


# ---------- helpers ----------
def _chunk_text(text: str, limit: int) -> list[str]:
    text = text.strip()
    if len(text) <= limit:
        return [text]
    parts, cur = [], ""
    for sent in re.split(r"(?<=[.!?।])\s+", text):
        if len(cur) + len(sent) + 1 > limit and cur:
            parts.append(cur)
            cur = sent
        else:
            cur = f"{cur} {sent}".strip()
    if cur:
        parts.append(cur)
    return parts


def _collect_text(node: Any) -> str:
    """Document AI result shapes vary (blocks/pages/markdown). Collect every text-ish leaf in order."""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "\n".join(t for t in (_collect_text(n) for n in node) if t)
    if isinstance(node, dict):
        for k in ("markdown", "md", "text", "content"):
            if isinstance(node.get(k), str) and node[k].strip():
                return node[k]
        return "\n".join(t for t in (_collect_text(v) for k, v in node.items()
                                     if k not in ("job_id", "status", "bbox", "id")) if t)
    return ""


def parse_json_loose(txt: str) -> Any:
    txt = (txt or "").strip()
    txt = re.sub(r"^```(?:json)?|```$", "", txt, flags=re.M).strip()
    txt = re.sub(r"<think>.*?</think>", "", txt, flags=re.S).strip()
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        m = re.search(r"(\{.*\}|\[.*\])", txt, flags=re.S)
        if m:
            try:
                return json.loads(m.group(1))
            except json.JSONDecodeError:
                pass
    raise UpstreamError("Model did not return valid JSON", code="bad_model_json")


_client: SarvamClient | None = None


def get_sarvam() -> SarvamClient:
    global _client
    if _client is None:
        _client = SarvamClient()
    return _client
