"""Quick end-to-end check of DB + every Sarvam API BiteMe.ai uses.  python -m scripts.smoke_test"""
import time

checks = []


def check(name, fn):
    t0 = time.perf_counter()
    try:
        r = fn()
        checks.append(("PASS", name, round((time.perf_counter() - t0) * 1000), str(r)[:90]))
    except Exception as e:  # noqa: BLE001
        checks.append(("FAIL", name, round((time.perf_counter() - t0) * 1000), f"{type(e).__name__}: {e}"[:90]))


from app.db.repos.foods import food_count  # noqa: E402
from app.providers import decisions, llm, stt, translate, tts  # noqa: E402

check("db: foods table", food_count)
check("llm: 105B", lambda: llm.chat_text("One sentence.", "Is dal tadka high in protein?"))
check("prism: choice", lambda: decisions.decide({"goal": "weight loss"}, {"q": decisions.choice(
    "Lighter dinner?", {"a": "tandoori paneer tikka", "b": "chole bhature"})})["q"].get("choice"))
check("translate: en->ta", lambda: translate.translate("Less oil, please.", "ta-IN", source="en-IN"))
audio = {}
check("tts: hi-IN", lambda: audio.setdefault("a", tts.synthesize("मुझे पनीर टिक्का चाहिए।", "hi-IN")).model)
check("stt: loop", lambda: stt.transcribe(audio["a"].audio, filename="a.wav", content_type="audio/wav",
                                          keyterms=["paneer tikka"]).text)
for c in checks:
    print(f"{c[0]}  {c[2]:>6} ms  {c[1]:22} {c[3]}")
