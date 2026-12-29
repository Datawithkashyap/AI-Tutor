import json
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import Response
from pydantic import BaseModel
from dotenv import load_dotenv
from app.services.tutor_engine import generate_tutor_response, verify_answer, generate_verified_tutor_response, synthesize_voice_bytes

load_dotenv()
from contextlib import asynccontextmanager
from app.services.db_init import init_k12_tables

@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        init_k12_tables()
    except Exception as db_exc:
        print(f"WARNING: Database unavailable at startup, continuing without DB: {db_exc}")
    yield

app = FastAPI(title="K-12 AI Tutor API", version="2.0", lifespan=lifespan)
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
    answer, verification = generate_verified_tutor_response(req.grade, req.subject, req.chapter, req.mode, req.language, req.question)
    return {"answer": answer, "verification": verification}

@app.post("/api/v1/tutor/voice")
def get_voice(req: VoiceRequest):
    audio = synthesize_voice_bytes(req.text, req.language)
    return Response(content=audio, media_type="audio/mpeg")

# --- Enhanced Tutor V3 Endpoints ---
from fastapi import UploadFile, File, Form
from fastapi.responses import StreamingResponse
from pydantic import BaseModel as _EnhModel
from app.services.enhanced_tutor import answer_enhanced, stream_enhanced, solve_image_doubt, record_attempt, get_due_reviews

class EnhancedRequest(_EnhModel):
    grade: str
    subject: str
    chapter: str
    question: str
    language: str = "English"
    mode: str = "Concise Notes + Diagram"
    hint_level: int = 0
    use_web: bool = False

class AttemptRequest(_EnhModel):
    student_id: str = "default_student"
    grade: str
    subject: str
    chapter: str
    question: str
    is_correct: bool
    misconception: str = ""

@app.post("/api/v1/tutor/enhanced")
def tutor_enhanced(req: EnhancedRequest):
    return answer_enhanced(**req.model_dump())

@app.post("/api/v1/tutor/stream")
def tutor_stream(req: EnhancedRequest):
    return StreamingResponse(
        stream_enhanced(req.grade, req.subject, req.chapter, req.question, req.language, req.mode, req.hint_level),
        media_type="text/plain",
    )

@app.post("/api/v1/tutor/image")
async def tutor_image(
    file: UploadFile = File(...),
    question: str = Form("Solve this step by step."),
    grade: str = Form("10"),
    subject: str = Form("Mathematics"),
    language: str = Form("English"),
):
    data = await file.read()
    return solve_image_doubt(data, file.content_type or "image/png", question, grade, subject, language)

@app.post("/api/v1/mastery/record")
def mastery_record(req: AttemptRequest):
    return record_attempt(**req.model_dump())

@app.get("/api/v1/mastery/{student_id}")
def mastery_due(student_id: str):
    return {"reviews": get_due_reviews(student_id)}
# --- Phase 2: Health, Metrics, Auth & Privacy ---
from fastapi import Depends, HTTPException
from pydantic import BaseModel
import psycopg2
from app.services.security import (
    DB_URL as _SEC_DB_URL, init_users_table, hash_password, verify_password,
    create_access_token, get_current_student, delete_student_data,
)
from app.services.observability import check_health, summarize_metrics, log_event

class AuthPayload(BaseModel):
    student_id: str
    password: str
    grade: str = "10"
    display_name: str = ""

@app.get("/healthz")
def healthz():
    return check_health()

@app.get("/api/v1/metrics/summary")
def metrics_summary():
    return summarize_metrics()

@app.post("/api/v1/auth/register")
def register_student(p: AuthPayload):
    init_users_table()
    sid = p.student_id.strip().lower()
    if len(sid) < 3 or len(p.password) < 6:
        raise HTTPException(status_code=400, detail="student_id >= 3 chars and password >= 6 chars required")
    conn = psycopg2.connect(_SEC_DB_URL); cur = conn.cursor()
    try:
        cur.execute(
            "INSERT INTO k12_users (student_id, display_name, grade, password_hash) VALUES (%s, %s, %s, %s);",
            (sid, p.display_name.strip(), p.grade.strip(), hash_password(p.password)),
        )
        conn.commit()
    except psycopg2.IntegrityError:
        conn.rollback(); cur.close(); conn.close()
        raise HTTPException(status_code=409, detail="student_id already registered")
    cur.close(); conn.close()
    log_event("auth_register", student_id=sid)
    return {"student_id": sid, "access_token": create_access_token(sid, p.grade)}

@app.post("/api/v1/auth/login")
def login_student(p: AuthPayload):
    init_users_table()
    sid = p.student_id.strip().lower()
    conn = psycopg2.connect(_SEC_DB_URL); cur = conn.cursor()
    cur.execute("SELECT password_hash, grade FROM k12_users WHERE student_id = %s;", (sid,))
    row = cur.fetchone(); cur.close(); conn.close()
    if not row or not verify_password(p.password, row[0]):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    log_event("auth_login", student_id=sid)
    return {"student_id": sid, "access_token": create_access_token(sid, row[1])}

@app.delete("/api/v1/privacy/me")
def erase_my_data(user: dict = Depends(get_current_student)):
    res = delete_student_data(user["sub"])
    log_event("privacy_delete", student_id=user["sub"], **res)
    return res

# --- Phase 3: RRF Citations, Prerequisite Graph & CBSE Step Grader ---
from app.services.hybrid_rag_v3 import retrieve_rrf_with_citations
from app.services.adaptive_pedagogy import get_prerequisites, sm2_next_review, grade_cbse_answer

class RRFQuery(BaseModel):
    grade: str
    subject: str
    question: str
    top_k: int = 5

class CBSEGradeRequest(BaseModel):
    grade: str
    subject: str
    question: str
    student_answer: str
    max_marks: int = 3

@app.post("/api/v1/rag/rrf")
def rag_rrf(req: RRFQuery):
    return retrieve_rrf_with_citations(req.grade, req.subject, req.question, req.top_k)

@app.get("/api/v1/adaptive/prereqs/{grade}/{subject}/{chapter}")
def adaptive_prereqs(grade: str, subject: str, chapter: str):
    return {"grade": grade, "subject": subject, "chapter": chapter, "prerequisites": get_prerequisites(grade, subject, chapter)}

@app.post("/api/v1/cbse/grade")
def cbse_grade(req: CBSEGradeRequest):
    return grade_cbse_answer(req.grade, req.subject, req.question, req.student_answer, req.max_marks)

from fastapi.responses import FileResponse
from app.services.video_explainer import generate_explainer_video

class VideoRequest(BaseModel):
    question: str
    answer: str
    language: str = "English"

@app.post("/api/v1/tutor/video")
def create_video_explanation(req: VideoRequest):
    mp4_path = generate_explainer_video(req.question, req.answer, req.language)
    return FileResponse(mp4_path, media_type="video/mp4", filename="explanation.mp4")


from fastapi import Request
from fastapi.responses import JSONResponse
import traceback

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    tb = traceback.format_exc()
    print("=== BACKEND ERROR ===", tb)
    return JSONResponse(
        status_code=500,
        content={
            "error": f"{type(exc).__name__}: {exc}",
            "path": str(request.url.path),
        },
    )

@app.get("/health")
def health_check():
    return {"status": "ok"}

@app.post("/tutor/revision/from-text")
async def revision_from_text(payload: dict):
    from app.services.tutor_engine import generate_revision_from_text

    raw_text = (payload.get("text") or "").strip()
    if not raw_text:
        return {"error": "No text provided."}
    grade = str(payload.get("grade", "8"))
    subject = str(payload.get("subject", "Science"))
    language = str(payload.get("language", "English"))

    return generate_revision_from_text(
        text=raw_text, grade=grade, subject=subject, language=language
    )
