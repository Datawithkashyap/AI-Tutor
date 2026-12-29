import os
from google import genai
from google.genai import types
from dotenv import load_dotenv

load_dotenv(override=True)
API_KEY = os.getenv("GEMINI_API_KEY", "")
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
_CLIENT = genai.Client(api_key=API_KEY) if API_KEY else None

def transcribe_student_audio(audio_bytes: bytes, mime_type: str = "audio/wav", language: str = "English") -> str:
    if _CLIENT is None:
        return "GEMINI_API_KEY missing in .env"
    resp = _CLIENT.models.generate_content(
        model=MODEL,
        contents=[
            f"Transcribe this student question accurately in {language}. Output ONLY the transcript text.",
            types.Part.from_bytes(data=audio_bytes, mime_type=mime_type),
        ],
        config=types.GenerateContentConfig(temperature=0.0),
    )
    return (resp.text or "").strip()