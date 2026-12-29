import json, os
from datetime import datetime, timedelta, timezone
from google import genai
from google.genai import types
from dotenv import load_dotenv

load_dotenv(override=True)
API_KEY = os.getenv("GEMINI_API_KEY", "")
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
_CLIENT = genai.Client(api_key=API_KEY) if API_KEY else None

# Expandable CBSE/NCERT cross-grade prerequisite graph
PREREQ_GRAPH = {
    ("10", "Mathematics", "Real Numbers"): [("9", "Mathematics", "Number Systems")],
    ("10", "Mathematics", "Polynomials"): [("9", "Mathematics", "Polynomials")],
    ("10", "Mathematics", "Quadratic Equations"): [("9", "Mathematics", "Linear Equations in Two Variables")],
    ("10", "Mathematics", "Triangles"): [("9", "Mathematics", "Triangles")],
    ("10", "Science", "Electricity"): [("8", "Science", "Chemical Effects of Electric Current")],
    ("12", "Physics", "Electrostatics"): [("11", "Physics", "Laws of Motion")],
    ("12", "Mathematics", "Integrals"): [("11", "Mathematics", "Limits and Derivatives")],
}

def get_prerequisites(grade: str, subject: str, chapter: str) -> list[dict]:
    ch_low = chapter.lower()
    hits = []
    for (g, s, c), prereqs in PREREQ_GRAPH.items():
        if str(grade) == g and subject.lower() in s.lower() and c.lower() in ch_low:
            for pg, ps, pc in prereqs:
                hits.append({"grade": pg, "subject": ps, "chapter": pc})
    return hits

def sm2_next_review(quality: int, reps: int = 0, interval_days: int = 1, ease: float = 2.5) -> dict:
    """SM-2 spaced repetition scheduler (quality: 0=blackout .. 5=perfect)."""
    q = max(0, min(5, int(quality)))
    if q < 3:
        reps, interval_days = 0, 1
    else:
        if reps == 0:
            interval_days = 1
        elif reps == 1:
            interval_days = 6
        else:
            interval_days = max(1, round(interval_days * ease))
        reps += 1
    ease = max(1.3, round(ease + (0.1 - (5 - q) * (0.08 + (5 - q) * 0.02)), 2))
    due = (datetime.now(timezone.utc) + timedelta(days=interval_days)).isoformat()
    return {"reps": reps, "interval_days": interval_days, "ease": ease, "next_review_at": due}

def grade_cbse_answer(grade: str, subject: str, question: str, student_answer: str, max_marks: int = 3) -> dict:
    if _CLIENT is None:
        return {"error": "GEMINI_API_KEY missing in .env"}
    prompt = (
        f"You are a CBSE Class {grade} {subject} board examiner. Grade this {max_marks}-mark answer using step-marking.\n"
        f"Question: {question}\nStudent Answer: {student_answer}\n\n"
        "Return strict JSON only with keys: "
        '{"score": number, "max_marks": number, "step_breakdown": [{"step": str, "marks_awarded": number, "feedback": str}], '
        '"error_step": str, "misconception": str, "model_answer": str}'
    )
    resp = _CLIENT.models.generate_content(
        model=MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(temperature=0.1, response_mime_type="application/json"),
    )
    try:
        return json.loads(resp.text)
    except Exception:
        return {"raw_feedback": resp.text, "max_marks": max_marks}