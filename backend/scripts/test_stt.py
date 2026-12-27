from pathlib import Path
from app.providers.stt import transcribe

audio = Path("test_audio.wav").read_bytes()

result = transcribe(
    audio,
    filename="test_audio.wav",
    content_type="audio/wav"
)

print("Transcript:", result.text)
print("Language:", result.language_code)
