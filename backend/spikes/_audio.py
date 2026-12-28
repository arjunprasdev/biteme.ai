"""WAV/PCM helpers and test-speech synthesis shared by the STT and TTS spikes."""
from __future__ import annotations

import base64
import io
import wave
from dataclasses import dataclass

import httpx
import numpy as np

from spikes._common import SpikeError, call, short

SAMPLE_RATE = 16000


@dataclass
class Clip:
    label: str
    language: str
    text: str
    pcm: bytes  # mono s16le
    sample_rate: int

    @property
    def duration_ms(self) -> float:
        return len(self.pcm) / 2 / self.sample_rate * 1000


def wav_to_pcm(data: bytes, *, target_rate: int = SAMPLE_RATE) -> tuple[bytes, int]:
    """Decode a PCM WAV to mono s16le at target_rate (linear resample when needed)."""
    with wave.open(io.BytesIO(data)) as w:
        channels, width, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
        frames = w.readframes(w.getnframes())
    if width != 2:
        raise SpikeError(f"WAV must be 16-bit PCM (got {width * 8}-bit)")
    samples = np.frombuffer(frames, dtype="<i2").astype(np.float32)
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    if rate != target_rate:
        n = int(len(samples) * target_rate / rate)
        samples = np.interp(np.linspace(0, len(samples) - 1, n), np.arange(len(samples)), samples)
    return np.clip(samples, -32768, 32767).astype("<i2").tobytes(), target_rate


def pad(pcm: bytes, rate: int, *, lead_ms: int, tail_ms: int) -> bytes:
    return b"\x00\x00" * int(rate * lead_ms / 1000) + pcm + b"\x00\x00" * int(rate * tail_ms / 1000)


def speech_bounds_ms(pcm: bytes, rate: int, *, window_ms: int = 20, threshold: float = 0.02) -> tuple[float, float]:
    """First and last window whose RMS exceeds `threshold` × full scale."""
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
    win = max(1, int(rate * window_ms / 1000))
    n = len(samples) // win
    if n == 0:
        return 0.0, 0.0
    rms = np.sqrt((samples[: n * win].reshape(n, win) ** 2).mean(axis=1))
    voiced = np.nonzero(rms > threshold)[0]
    if voiced.size == 0:
        return 0.0, 0.0
    return float(voiced[0] * window_ms), float((voiced[-1] + 1) * window_ms)


def frames(pcm: bytes, rate: int, frame_ms: int) -> list[bytes]:
    size = int(rate * frame_ms / 1000) * 2
    return [pcm[i:i + size] for i in range(0, len(pcm), size)]


async def synthesize_wav(client: httpx.AsyncClient, text: str, language: str, *, model: str = "bulbul:v4-flash",
                         speaker: str | None = None, sample_rate: int = SAMPLE_RATE) -> bytes:
    body = {"text": text, "language_code": language, "model": model, "speech_sample_rate": sample_rate,
            "output_audio_codec": "wav"}
    if speaker:
        body["speaker"] = speaker
    res = await call(client, "POST", "/text-to-speech", json=body)
    audios = (res.body or {}).get("audios") if res.ok else None
    if not audios:
        raise SpikeError(f"TTS for test audio failed: HTTP {res.status} {short(res.body or res.text)}")
    return base64.b64decode(audios[0])


def wav_duration_ms(data: bytes) -> float | None:
    try:
        with wave.open(io.BytesIO(data)) as w:
            return w.getnframes() / w.getframerate() * 1000
    except (wave.Error, EOFError):
        return None
