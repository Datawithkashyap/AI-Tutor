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

def verify_answer(question: str, answer: str) -> dict:
    """Self-contained check verifying whether the answer matches the student's question."""
    import json, os
    from dotenv import load_dotenv
    load_dotenv(".env", override=True)
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key.startswith("your_"):
        return {
            "is_relevant": True,
            "score": 3,
            "status": "Needs Review",
            "reason": "Demo/missing API key ? live verification skipped."
        }
    try:
        from google import genai
        c = genai.Client(api_key=api_key)
        prompt = f"""
Check if the AI Tutor's answer actually answers the student's question.
Return strictly JSON: {{"is_relevant": true/false, "score": 1-5, "status": "Verified"|"Needs Review"|"Off-Topic", "reason": "short 1-line reason"}}

Question: {question}
Answer: {answer[:1000]}
"""
        raw = c.models.generate_content(model="gemini-3.5-flash-lite", contents=prompt).text
        cleaned = raw.strip().removeprefix("```json").removesuffix("```").strip()
        return json.loads(cleaned)
    except Exception as e:
        return {
            "is_relevant": True,
            "score": 3,
            "status": "Needs Review",
            "reason": f"Verification skipped: {type(e).__name__}"
        }

def generate_verified_tutor_response(
    grade: str, subject: str, chapter: str, mode: str, language: str, question: str
) -> tuple[str, dict]:
    """Generates a detailed, question-specific answer and auto-retries once if score < 4."""
    strict_question = f"""{question}

IMPORTANT INSTRUCTIONS FOR YOUR ANSWER:
1. Answer THIS EXACT question completely?do not give a generic chapter summary.
2. If asked for differences, include a clear Markdown comparison table with at least 4 points.
3. Include at least 2 concrete NCERT examples for every concept mentioned.
4. Draw a Mermaid flowchart specifically illustrating the exact topic/process asked in the question."""

    answer = generate_tutor_response(
        grade=grade, subject=subject, chapter=chapter,
        mode=mode, language=language, question=strict_question
    )
    ver = verify_answer(question, answer)

    if ver.get("score", 5) < 4:
        feedback = ver.get("reason", "Provide more detail, examples, and a topic-specific Mermaid diagram.")
        retry_question = f"""{strict_question}

PREVIOUS DRAFT WAS INCOMPLETE. FIX ALL OF THESE ISSUES:
- {feedback}"""
        answer = generate_tutor_response(
            grade=grade, subject=subject, chapter=chapter,
            mode=mode, language=language, question=retry_question
        )
        ver = verify_answer(question, answer)

    return format_quick_check(sanitize_mermaid_blocks(answer)), ver

def sanitize_mermaid_blocks(md_text: str) -> str:
    """Fixes doubled quotes and unquoted parentheses inside ```mermaid blocks."""
    import re

    def _fix_block(match):
        code = match.group(1)
        # 1. Collapse doubled quotes (""text"" -> "text")
        code = code.replace('""', '"')
        # 2. Clean node labels: ID[...] -> ID["..."]
        def _fix_node(m):
            node_id = m.group(1)
            label = m.group(2).strip().strip('"').replace('"', "'")
            return f'{node_id}["{label}"]'
        code = re.sub(r'([A-Za-z0-9_]+)\[([^\[\]\n]+)\]', _fix_node, code)
        # 3. Clean edge labels: -- ... --> -> -->| "..." |
        def _fix_edge(m):
            label = m.group(1).strip().strip('"').replace('"', "'")
            return f'-->|"{label}"|'
        code = re.sub(r'--\s*([^-\n>]+?)\s*-->', _fix_edge, code)
        return f"```mermaid\n{code.strip()}\n```"

    return re.sub(r'```mermaid\s*(.*?)\s*```', _fix_block, md_text, flags=re.S)

def format_quick_check(md_text: str) -> str:
    """Forces Quick Check MCQ options A/B/C/D and Answer onto separate Markdown lines."""
    import re
    # Put A), B), C), D) on separate indented lines when they appear inline
    md_text = re.sub(r'\s+([A-D]\))\s+', r'\n  - **\1** ', md_text)
    # Put Answer: on its own line below option D
    md_text = re.sub(r'\s+(\*?Answer:\*?)\s+', r'\n\n  **\1** ', md_text)
    return md_text

def generate_revision_from_text(
    text: str, grade: str = "8", subject: str = "Science", language: str = "English"
) -> dict:
    """Generates custom formulas/key facts, a Mermaid mind map, and PYQs from uploaded text."""
    import json
    import re

    prompt = f"""You are an expert Class {grade} {subject} teacher.
Read the uploaded study material below and create a revision pack in {language}.

UPLOADED MATERIAL:
{text[:7000]}

Return ONLY a valid JSON object with exactly these 3 keys (no markdown fences around the JSON):
{{
  "formulas": "Markdown list of key formulas, definitions, laws, and important facts from the material.",
  "mindmap": "graph TD\n  A[\"Main Topic\"] --> B[\"Subtopic 1\"]\n  A[\"Main Topic\"] --> C[\"Subtopic 2\"]",
  "pyqs": "Markdown list of 5 exam-style PYQs with brief model answers."
}}

Important rules for mindmap:
- Use valid Mermaid v11 `graph TD` syntax.
- Always enclose every node label in double quotes like A[\"Label\"].
"""

    raw = generate_tutor_response(
        grade=grade,
        subject=subject,
        chapter="Uploaded Notes",
        mode="Formula Sheet + Mind Map + PYQs",
        language=language,
        question=prompt,
    )

    cleaned = raw.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        data = json.loads(cleaned)
    except Exception:
        data = {
            "formulas": raw,
            "mindmap": 'graph TD\n  A["Uploaded Notes"] --> B["Key Concepts"]\n  A["Uploaded Notes"] --> C["Practice Questions"]',
            "pyqs": "Review the key points above and retry if JSON formatting was interrupted.",
        }

    # Sanitize mindmap if helper exists
    if "sanitize_mermaid_blocks" in globals() and data.get("mindmap"):
        wrapped = sanitize_mermaid_blocks(f"```mermaid\n{data['mindmap']}\n```")
        m = re.search(r"```mermaid\s*(.*?)\s*```", wrapped, flags=re.S)
        if m:
            data["mindmap"] = m.group(1).strip()

    return data
