import os

from sarvamai import SarvamAI
from dotenv import load_dotenv

print(os.getenv("SARVAM_API_KEY"))
client = SarvamAI(api_subscription_key=os.getenv("SARVAM_API_KEY"))

response = client.text.translate(
    input="Hello, how are you?",
    source_language_code="auto",
    target_language_code="hi-IN",
)
print(response)
