import json
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import Response
from pydantic import BaseModel
from dotenv import load_dotenv
from app.services.tutor_engine import generate_tutor_response, synthesize_voice_bytes

load_dotenv()
app = FastAPI(title="K-12 AI Tutor API", version="2.0")
CURRICULUM = json.loads(Path("app/data/curriculum.json").read_text(encoding="utf-8"))
REVISION_PATH = Path("app/data/revision/resources.json")

class AskRequest(BaseModel):
    grade: str
    subject: str
    chapter: str
    mode: str = "Concise Notes + Diagram"
    language: str = "English"
    question: str

class VoiceRequest(BaseModel):
    text: str
    language: str = "English"

@app.get("/api/v1/curriculum")
def get_curriculum():
    return CURRICULUM

@app.get("/api/v1/revision/{grade}/{subject}/{chapter}")
def get_revision(grade: str, subject: str, chapter: str):
    data = json.loads(REVISION_PATH.read_text(encoding="utf-8")) if REVISION_PATH.exists() else {}
    return data.get(grade, {}).get(subject, {}).get(chapter, {
        "formulas": ["No cheat sheet added yet for this chapter."],
        "pyq_templates": ["Add board questions in app/data/revision/resources.json."],
        "mindmap": "graph TD;\n  A[Chapter]-->B[Key Concepts];\n  A-->C[Practice PYQs];"
    })

@app.post("/api/v1/tutor/ask")
def ask_tutor(req: AskRequest):
    answer = generate_tutor_response(req.grade, req.subject, req.chapter, req.mode, req.language, req.question)
    return {"answer": answer}

@app.post("/api/v1/tutor/voice")
def get_voice(req: VoiceRequest):
    audio = synthesize_voice_bytes(req.text, req.language)
    return Response(content=audio, media_type="audio/mpeg")