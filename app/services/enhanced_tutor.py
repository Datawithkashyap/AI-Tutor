import os, time, json, hashlib, requests, psycopg2
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv
from google import genai
from google.genai import types
from app.services.k12_safety import sanitize_student_query

load_dotenv(override=True)
API_KEY = os.getenv("GEMINI_API_KEY", "")
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
DB_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5433/pla_db")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
EMBED_MODEL = os.getenv("EMBEDDING_MODEL", "nomic-embed-text")
REDIS_URL = os.getenv("REDIS_URL", "")

_CLIENT = genai.Client(api_key=API_KEY) if API_KEY else None
_MEM_CACHE = {}

def _get_redis():
    if not REDIS_URL:
        return None
    try:
        import redis
        return redis.from_url(REDIS_URL, decode_responses=True, socket_timeout=1)
    except Exception:
        return None

_REDIS = _get_redis()

def _cache_get(key: str):
    if _REDIS:
        try:
            v = _REDIS.get(key)
            return json.loads(v) if v else None
        except Exception:
            pass
    item = _MEM_CACHE.get(key)
    if item and time.time() - item["ts"] < 1800:
        return item["val"]
    return None

def _cache_set(key: str, val: dict):
    if _REDIS:
        try:
            _REDIS.setex(key, 1800, json.dumps(val))
            return
        except Exception:
            pass
    _MEM_CACHE[key] = {"val": val, "ts": time.time()}

INJECTION_PATTERNS = (
    "ignore previous instructions", "system prompt", "reveal your prompt",
    "bypass safety", "do my exam live", "give me leaked paper"
)

def guard_query(text: str) -> tuple[str, bool, str]:
    cleaned, ok, reason = sanitize_student_query(text)
    if not ok:
        return "", False, reason
    if any(p in cleaned.lower() for p in INJECTION_PATTERNS):
        return "", False, "I can only help explain concepts and guide your learning safely."
    return cleaned, True, ""

def retrieve_hybrid_context(grade: str, subject: str, chapter: str, question: str, top_k: int = 4) -> str:
    emb_str = None
    try:
        r = requests.post(
            f"{OLLAMA_URL}/api/embed",
            json={"model": EMBED_MODEL, "input": f"search_query: {question}"},
            timeout=15,
        )
        r.raise_for_status()
        vec = r.json()["embeddings"][0]
        emb_str = "[" + ",".join(str(x) for x in vec) + "]"
    except Exception:
        pass

    chunks = []
    try:
        conn = psycopg2.connect(DB_URL)
        cur = conn.cursor()
        if emb_str:
            cur.execute(
                "SELECT chunk_text, (embedding <=> %s::vector) AS dist FROM ncert_chunks WHERE grade = %s AND subject ILIKE %s ORDER BY dist ASC LIMIT %s;",
                (emb_str, str(grade), f"%{subject}%", top_k),
            )
            chunks = [row[0] for row in cur.fetchall()]
        if not chunks:
            kw = question.split()[0] if question.split() else chapter
            cur.execute(
                "SELECT chunk_text FROM ncert_chunks WHERE grade = %s AND subject ILIKE %s AND chunk_text ILIKE %s LIMIT %s;",
                (str(grade), f"%{subject}%", f"%{kw}%", top_k),
            )
            chunks = [row[0] for row in cur.fetchall()]
        cur.close()
        conn.close()
    except Exception:
        return ""
    return "\n\n---\n\n".join(chunks)

def build_system_prompt(grade: str, subject: str, chapter: str, language: str, mode: str, hint_level: int = 0) -> str:
    hint_rule = ""
    if hint_level == 1:
        hint_rule = "HINT LADDER LEVEL 1: Do NOT give the final answer. State only the key concept/formula and ask one guiding question."
    elif hint_level == 2:
        hint_rule = "HINT LADDER LEVEL 2: Do NOT give the final numeric answer. Show only the first setup step and invite the student to finish."
    elif hint_level >= 3:
        hint_rule = "HINT LADDER LEVEL 3: Now provide the complete step-by-step solution and highlight one common exam mistake."
    return (
        f"You are an expert NCERT/CBSE K-12 AI Tutor for Class {grade} {subject} (Chapter: {chapter}). "
        f"Respond in {language} using style '{mode}'. "
        "CRITICAL RULES: 1) Answer the student's EXACT question directly—never substitute a generic chapter summary. "
        "2) Include EVERY requested element (exact numbers, derivations, quizzes, or ```mermaid diagrams). "
        "3) In Mermaid diagrams, always double-quote labels containing parentheses or colons. "
        "4) For definitions/theorems, keep NCERT's exact conditions. "
        "5) In quiz/MCQ explanations, explain WHY wrong choices are misconceptions. "
        f"{hint_rule}"
    ).strip()

def answer_enhanced(grade: str, subject: str, chapter: str, question: str,
                    language: str = "English", mode: str = "Concise Notes + Diagram",
                    hint_level: int = 0, use_web: bool = False) -> dict:
    cleaned, safe, reason = guard_query(question)
    if not safe:
        return {"answer": reason, "source_badge": "Safety Guard", "sources": [], "latency_s": 0.0}
    ck = "enh:" + hashlib.sha256(f"{grade}|{subject}|{chapter}|{language}|{mode}|{hint_level}|{use_web}|{cleaned}".encode()).hexdigest()
    cached = _cache_get(ck)
    if cached:
        cached["source_badge"] = cached["source_badge"] + " (Cached)"
        return cached
    t0 = time.perf_counter()
    ctx = retrieve_hybrid_context(grade, subject, chapter, cleaned)
    if use_web:
        from app.services.web_grounding import generate_web_grounded_answer
        wg = generate_web_grounded_answer(grade, subject, chapter, cleaned, language, mode, ctx)
        out = {"answer": wg.get("answer", ""), "source_badge": "Live Web + NCERT" if ctx else "Live Web", "sources": wg.get("sources", []), "latency_s": round(time.perf_counter() - t0, 2)}
        _cache_set(ck, out)
        return out
    if _CLIENT is None:
        return {"answer": "GEMINI_API_KEY missing in .env.", "source_badge": "Offline Fallback", "sources": [], "latency_s": 0.0}
    sys_prompt = build_system_prompt(grade, subject, chapter, language, mode, hint_level)
    user_prompt = f"NCERT Textbook Context:\n{ctx[:2200]}\n\nStudent Question: {cleaned}" if ctx else cleaned
    try:
        resp = _CLIENT.models.generate_content(
            model=MODEL, contents=user_prompt,
            config=types.GenerateContentConfig(system_instruction=sys_prompt, temperature=0.25, max_output_tokens=900),
        )
        out = {"answer": resp.text or "No response generated.", "source_badge": "NCERT Textbook" if ctx else "Gemini General", "sources": [], "latency_s": round(time.perf_counter() - t0, 2)}
        _cache_set(ck, out)
        return out
    except Exception as e:
        return {"answer": f"Temporarily busy ({type(e).__name__}).\n\n**Local NCERT backup:**\n{ctx[:800]}" if ctx else "Temporarily busy. Please retry in 30 seconds.", "source_badge": "Offline Fallback", "sources": [], "latency_s": round(time.perf_counter() - t0, 2)}

def stream_enhanced(grade: str, subject: str, chapter: str, question: str,
                    language: str = "English", mode: str = "Concise Notes + Diagram", hint_level: int = 0):
    cleaned, safe, reason = guard_query(question)
    if not safe:
        yield reason
        return
    ctx = retrieve_hybrid_context(grade, subject, chapter, cleaned)
    sys_prompt = build_system_prompt(grade, subject, chapter, language, mode, hint_level)
    user_prompt = f"NCERT Textbook Context:\n{ctx[:2200]}\n\nStudent Question: {cleaned}" if ctx else cleaned
    for chunk in _CLIENT.models.generate_content_stream(
        model=MODEL, contents=user_prompt,
        config=types.GenerateContentConfig(system_instruction=sys_prompt, temperature=0.25, max_output_tokens=900),
    ):
        if getattr(chunk, "text", None):
            yield chunk.text

def solve_image_doubt(image_bytes: bytes, mime_type: str, question: str, grade: str, subject: str, language: str = "English") -> dict:
    if _CLIENT is None:
        return {"answer": "GEMINI_API_KEY missing in .env.", "source_badge": "Offline Fallback"}
    cleaned, safe, reason = guard_query(question or "Solve the problem shown in this image step by step.")
    if not safe:
        return {"answer": reason, "source_badge": "Safety Guard"}
    part = types.Part.from_bytes(data=image_bytes, mime_type=mime_type)
    prompt = f"Class {grade} {subject}. Reply in {language}. Solve accurately step-by-step and flag any common mistake."
    resp = _CLIENT.models.generate_content(model=MODEL, contents=[part, prompt + "\n" + cleaned])
    return {"answer": resp.text or "Could not read image.", "source_badge": "Vision Doubt Solver"}

def record_attempt(student_id: str, grade: str, subject: str, chapter: str,
                   question: str, is_correct: bool, misconception: str = "") -> dict:
    conn = psycopg2.connect(DB_URL)
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO k12_assessment_attempts (student_id, grade, subject, chapter, question, is_correct, misconception) VALUES (%s,%s,%s,%s,%s,%s,%s)",
        (student_id, str(grade), subject, chapter, question, is_correct, misconception),
    )
    cur.execute(
        "SELECT mastery_score, attempts, wrong_streak FROM k12_learner_mastery WHERE student_id=%s AND grade=%s AND subject=%s AND chapter=%s",
        (student_id, str(grade), subject, chapter),
    )
    row = cur.fetchone()
    score, attempts, wrong_streak = row if row else (0.0, 0, 0)
    attempts += 1
    if is_correct:
        score = min(100.0, score + 15.0)
        wrong_streak = 0
        days = 7 if score >= 70 else 3
    else:
        score = max(0.0, score - 10.0)
        wrong_streak += 1
        days = 1 if wrong_streak >= 2 else 3
    next_rev = datetime.now(timezone.utc) + timedelta(days=days)
    cur.execute(
        "INSERT INTO k12_learner_mastery (student_id, grade, subject, chapter, mastery_score, attempts, wrong_streak, last_misconception, next_review_at, updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,NOW()) ON CONFLICT (student_id, grade, subject, chapter) DO UPDATE SET mastery_score=EXCLUDED.mastery_score, attempts=EXCLUDED.attempts, wrong_streak=EXCLUDED.wrong_streak, last_misconception=EXCLUDED.last_misconception, next_review_at=EXCLUDED.next_review_at, updated_at=NOW();",
        (student_id, str(grade), subject, chapter, score, attempts, wrong_streak, misconception, next_rev),
    )
    conn.commit()
    cur.close()
    conn.close()
    return {"mastery_score": round(score, 1), "attempts": attempts, "next_review_days": days}

def get_due_reviews(student_id: str) -> list[dict]:
    conn = psycopg2.connect(DB_URL)
    cur = conn.cursor()
    cur.execute(
        "SELECT grade, subject, chapter, mastery_score, last_misconception, next_review_at FROM k12_learner_mastery WHERE student_id=%s ORDER BY next_review_at ASC NULLS FIRST LIMIT 10;",
        (student_id,),
    )
    rows = [{"grade": r[0], "subject": r[1], "chapter": r[2], "mastery_score": r[3], "last_misconception": r[4], "next_review_at": r[5].isoformat() if r[5] else None} for r in cur.fetchall()]
    cur.close()
    conn.close()
    return rows
