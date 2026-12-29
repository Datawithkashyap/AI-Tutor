import os
import time
from functools import lru_cache
from dotenv import load_dotenv
from google import genai
from google.genai import types
from mermaid_utils import sanitize_mermaid_blocks_in_markdown

load_dotenv(override=True)

_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
_MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
_CLIENT = genai.Client(api_key=_API_KEY) if _API_KEY else None


@lru_cache(maxsize=128)
def _cached_generate(grade: str, subject: str, chapter: str, mode: str, question: str) -> str:
    prompt = f"""
You are a concise AI Tutor for Class {grade} {subject} (Chapter: {chapter}).
Mode: {mode}
Question: {question}

Reply briefly in this exact format:
1. **Direct Answer:** 2-3 crisp lines.
2. **Key Points:** 3 short bullets.
3. **Visual Diagram (only if helpful):** Valid ```mermaid``` `graph TD` with ALL node labels ("...") and edge labels |"..."| in double quotes.
4. **Quick Check:** 1 short MCQ with answer at the bottom.
"""
    t0 = time.perf_counter()
    resp = _CLIENT.models.generate_content(
        model=_MODEL_NAME,
        contents=prompt,
        config=types.GenerateContentConfig(
            max_output_tokens=600,
            temperature=0.3,
        ),
    )
    elapsed = time.perf_counter() - t0
    print(f"[TIMING] {_MODEL_NAME} responded in {elapsed:.2f}s")
    text = resp.text or "No response text returned by Gemini."
    return sanitize_mermaid_blocks_in_markdown(text)


def generate_tutor_response(grade: str, subject: str, chapter: str, mode: str, question: str, language: str = "English", **kwargs) -> str:
    if not _CLIENT:
        return (
            "**[Demo Mode - Add GEMINI_API_KEY in .env for live AI]**\n\n"
            f"Showing concise template for **Class {grade} - {subject} - {chapter}**:\n\n"
            "```mermaid\ngraph TD\n"
            '  A["Cell (+ / -)"] -->|"Current (A)"| B["Switch (Closed)"]\n'
            '  B --> C["Bulb Glows"]\n'
            "```"
        )
    try:
        return _cached_generate(grade, subject, chapter, mode, question.strip())
    except Exception as e:
        return f"**Gemini API Error ({_MODEL_NAME}):** {type(e).__name__}: {e}"


def synthesize_voice_bytes(text: str, language: str = "en") -> bytes:
    """Convert tutor text to MP3 bytes (audio/mpeg) using gTTS."""
    import io
    import re
    from gtts import gTTS

    # Strip Mermaid code blocks and markdown symbols so voice reads cleanly
    clean = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    clean = re.sub(r"[*_#>`]+", "", clean).strip()
    if not clean:
        clean = "Here is your answer."

    lang_code = (language or "en").strip().lower()[:2]
    buf = io.BytesIO()
    gTTS(text=clean[:2000], lang=lang_code).write_to_fp(buf)
    buf.seek(0)
    return buf.read()


def retrieve_ncert_context(
    grade: str,
    subject: str,
    chapter: str,
    question: str,
    top_k: int = 3,
) -> str:
    """Fetch grounded NCERT context chunks from PostgreSQL (pgvector) if available."""
    db_url = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5433/pla_db")
    try:
        import psycopg2
        with psycopg2.connect(db_url, connect_timeout=3) as conn:
            with conn.cursor() as cur:
                # Try ncert_chunks first, then curriculum_chunks (whichever exists in pla_db)
                cur.execute(
                    """
                    SELECT content FROM ncert_chunks
                    WHERE grade = %s AND subject ILIKE %s AND chapter ILIKE %s
                    LIMIT %s
                    """,
                    (str(grade), subject, chapter, top_k),
                )
                rows = cur.fetchall()
                return "\n\n".join(r[0] for r in rows if r and r[0])
    except Exception:
        return ""


# --- SAFE_429_WRAPPER_V1 ---
import time as _sw_time
import hashlib as _sw_hashlib
import inspect as _sw_inspect

_SW_CACHE = {}
_SW_CACHE_TTL = 1800  # 30 minutes
_ORIG_GENERATE_TUTOR_RESPONSE = generate_tutor_response

def _sw_is_quota_or_busy(val) -> bool:
    s = str(val or "")
    low = s.lower()
    return (
        "429" in s
        or "resource_exhausted" in low
        or "503" in s
        or "unavailable" in low
        or "quota" in low
    )

def _sw_extract_fields(args, kwargs):
    try:
        sig = _sw_inspect.signature(_ORIG_GENERATE_TUTOR_RESPONSE)
        bound = sig.bind_partial(*args, **kwargs)
        bound.apply_defaults()
        d = bound.arguments
    except Exception:
        d = dict(kwargs)
    return (
        str(d.get("grade", "")),
        str(d.get("subject", "")),
        str(d.get("chapter", "")),
        str(d.get("question", d.get("prompt", ""))),
        str(d.get("language", "English")),
        str(d.get("mode", "Concise Notes + Diagram")),
    )

def generate_tutor_response(*args, **kwargs):
    grade, subject, chapter, question, language, mode = _sw_extract_fields(args, kwargs)
    raw_key = f"{grade}|{subject}|{chapter}|{language}|{mode}|{question.strip().lower()}"
    ck = _sw_hashlib.sha256(raw_key.encode("utf-8")).hexdigest()

    cached = _SW_CACHE.get(ck)
    if cached and (_sw_time.time() - cached["ts"] < _SW_CACHE_TTL):
        return cached["answer"]

    last_err = None
    for attempt in range(2):  # 1 initial try + 1 short backoff retry
        try:
            ans = _ORIG_GENERATE_TUTOR_RESPONSE(*args, **kwargs)
            if isinstance(ans, str) and ans.strip() and not _sw_is_quota_or_busy(ans):
                _SW_CACHE[ck] = {"answer": ans, "ts": _sw_time.time()}
                return ans
            if _sw_is_quota_or_busy(ans):
                last_err = ans
                if attempt == 0:
                    _sw_time.sleep(2.0)
                    continue
                break
            return ans
        except Exception as e:
            last_err = e
            if attempt == 0 and _sw_is_quota_or_busy(e):
                _sw_time.sleep(2.0)
                continue
            break

    # Graceful fallback when Gemini is rate-limited / unavailable
    local_ctx = ""
    try:
        local_ctx = retrieve_ncert_context(grade, subject, chapter, question) or ""
    except Exception:
        local_ctx = ""

    try:
        from app.services.web_grounding import generate_web_grounded_answer
        wg = generate_web_grounded_answer(
            grade=grade,
            subject=subject,
            chapter=chapter,
            question=question,
            language=language,
            mode=mode,
            local_context=local_ctx,
        )
        ans = wg.get("answer", "")
        if ans.strip():
            return ans
    except Exception:
        pass

    lines = [
        "Gemini is temporarily busy (rate limit reached), so here is a safe backup response:"
    ]
    if local_ctx.strip():
        lines.append("\n**From your local NCERT notes:**\n" + local_ctx[:800])
    else:
        lines.append("\nPlease wait 30?60 seconds and ask your question again.")
    return "\n".join(lines)
