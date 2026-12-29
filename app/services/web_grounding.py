import os
import time
import hashlib
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv(override=True)
API_KEY = os.getenv("GEMINI_API_KEY", "")
PRIMARY_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
FALLBACK_MODELS = [
    m.strip() for m in os.getenv("GEMINI_FALLBACK_MODELS", "").split(",") if m.strip()
]
_CLIENT = genai.Client(api_key=API_KEY) if API_KEY else None

# Simple in-memory cache: key -> {"data": dict, "ts": float}
_CACHE = {}
CACHE_TTL_SEC = 1800  # 30 minutes

WEB_TRIGGER_KEYWORDS = (
    "latest", "current", "today", "recent", "2024", "2025", "2026",
    "news", "update", "syllabus", "cbse", "ncert", "isro", "nasa",
    "real world", "real-world", "application", "example", "career",
    "new discovery", "exam date", "cutoff", "olympiad", "ai ", "climate"
)

def needs_web_search(question: str, local_context: str = "") -> bool:
    q = question.lower()
    if any(k in q for k in WEB_TRIGGER_KEYWORDS):
        return True
    return not (local_context or "").strip()

def _cache_key(grade, subject, chapter, question, language, mode) -> str:
    raw = f"{grade}|{subject}|{chapter}|{language}|{mode}|{question.strip().lower()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

def _is_quota_error(err: Exception) -> bool:
    msg = str(err)
    return "429" in msg or "RESOURCE_EXHAUSTED" in msg or "quota" in msg.lower()

def _is_retryable(err: Exception) -> bool:
    msg = str(err)
    return _is_quota_error(err) or "503" in msg or "UNAVAILABLE" in msg

def _ddg_search(query: str, max_results: int = 5) -> list[dict]:
    """Free K-12 web fallback using DuckDuckGo (no API key needed)."""
    try:
        from ddgs import DDGS
        results = []
        with DDGS() as ddgs:
            for r in ddgs.text(query, max_results=max_results):
                url = r.get("href") or r.get("url") or ""
                title = r.get("title") or url
                snippet = r.get("body") or ""
                if url:
                    results.append({"title": title, "url": url, "snippet": snippet})
        return results
    except Exception:
        return []

def _extract_grounding_sources(resp) -> list[dict]:
    sources, seen = [], set()
    try:
        candidates = getattr(resp, "candidates", []) or []
        if candidates:
            gm = getattr(candidates[0], "grounding_metadata", None)
            chunks = getattr(gm, "grounding_chunks", []) or [] if gm else []
            for ch in chunks:
                web = getattr(ch, "web", None)
                uri = getattr(web, "uri", None) if web else None
                if uri and uri not in seen:
                    seen.add(uri)
                    sources.append({
                        "title": getattr(web, "title", None) or uri,
                        "url": uri,
                    })
    except Exception:
        pass
    return sources[:5]

def _call_gemini(prompt: str, system_rules: str, use_google_search: bool = False):
    models_to_try = [PRIMARY_MODEL] + [m for m in FALLBACK_MODELS if m != PRIMARY_MODEL]
    last_err = None

    for model_name in models_to_try:
        for attempt in range(2):  # 1 initial call + 1 short backoff retry
            try:
                cfg_kwargs = {
                    "system_instruction": system_rules,
                    "temperature": 0.3,
                    "max_output_tokens": 700,
                }
                if use_google_search:
                    cfg_kwargs["tools"] = [types.Tool(google_search=types.GoogleSearch())]

                resp = _CLIENT.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(**cfg_kwargs),
                )
                return resp, model_name, None
            except Exception as e:
                last_err = e
                # If rate-limited on first attempt, wait briefly once and retry
                if attempt == 0 and _is_retryable(e):
                    time.sleep(2.0)
                    continue
                break
    return None, None, last_err

def generate_web_grounded_answer(
    grade: str,
    subject: str,
    chapter: str,
    question: str,
    language: str = "English",
    mode: str = "Concise Notes + Diagram",
    local_context: str = "",
) -> dict:
    # 1) Cache hit -> zero API cost
    ck = _cache_key(grade, subject, chapter, question, language, mode)
    cached = _CACHE.get(ck)
    if cached and (time.time() - cached["ts"] < CACHE_TTL_SEC):
        out = dict(cached["data"])
        out["provider"] = f"{out.get('provider', 'cache')} (cached)"
        return out

    system_rules = (
        f"You are an expert K-12 AI Tutor for Class {grade} {subject} (Chapter: {chapter}). "
        f"Reply in {language} using style '{mode}'. "
        "Connect textbook concepts to accurate, modern real-world learning scenarios "
        "appropriate for school students (NCERT/CBSE, ISRO, NASA, everyday science, careers). "
        "Keep answers concise and student-friendly. "
        "If adding a Mermaid diagram, always double-quote labels with parentheses or colons."
    )

    base_prompt = question
    if local_context and local_context.strip():
        base_prompt = (
            f"Textbook Context:\n{local_context[:1800]}\n\nStudent Question: {question}"
        )

    if _CLIENT is not None:
        # 2) Try Gemini + built-in Google Search grounding first
        resp, used_model, err = _call_gemini(base_prompt, system_rules, use_google_search=True)
        if resp is not None and (resp.text or "").strip():
            sources = _extract_grounding_sources(resp)
            result = {
                "answer": resp.text,
                "sources": sources,
                "used_web": len(sources) > 0,
                "provider": f"gemini-google-search ({used_model})",
                "rate_limited": False,
            }
            _CACHE[ck] = {"data": result, "ts": time.time()}
            return result

        # 3) Fallback: Free DuckDuckGo web search + plain Gemini (avoids Search Grounding quota)
        ddg_query = f"Class {grade} {subject} {chapter} {question} NCERT CBSE"
        ddg_items = _ddg_search(ddg_query, max_results=4)
        web_snippets = "\n".join(
            f"- {item['title']}: {item['snippet']} ({item['url']})" for item in ddg_items
        )
        synth_prompt = base_prompt
        if web_snippets:
            synth_prompt = (
                f"Recent Web Snippets for K-12 Context:\n{web_snippets}\n\n{base_prompt}"
            )
        resp2, used_model2, err2 = _call_gemini(synth_prompt, system_rules, use_google_search=False)
        if resp2 is not None and (resp2.text or "").strip():
            result = {
                "answer": resp2.text,
                "sources": [{"title": i["title"], "url": i["url"]} for i in ddg_items],
                "used_web": len(ddg_items) > 0,
                "provider": f"ddg+gemini ({used_model2})",
                "rate_limited": _is_quota_error(err) if err else False,
            }
            _CACHE[ck] = {"data": result, "ts": time.time()}
            return result

        # 4) Graceful non-crashing fallback when Gemini quota is completely exhausted
        lines = [
            "Gemini API rate limit reached right now, so here is a quick study backup (no crash!):"
        ]
        if local_context and local_context.strip():
            lines.append("\n**From your local NCERT notes:**\n" + local_context[:800])
        if ddg_items:
            lines.append("\n**Verified web study links you can open right now:**")
            for item in ddg_items:
                lines.append(f"- [{item['title']}]({item['url']}): {item['snippet']}")
        elif not local_context:
            lines.append("\nPlease wait ~30?60 seconds and ask again, or add a billing plan / fallback model in `.env`.")
        return {
            "answer": "\n".join(lines),
            "sources": [{"title": i["title"], "url": i["url"]} for i in ddg_items],
            "used_web": len(ddg_items) > 0,
            "provider": "offline-fallback",
            "rate_limited": True,
        }

    # No API key at all -> still serve free DuckDuckGo study links
    ddg_items = _ddg_search(f"Class {grade} {subject} {chapter} {question}", max_results=4)
    return {
        "answer": "GEMINI_API_KEY is missing in `.env`. Showing web study links instead.",
        "sources": [{"title": i["title"], "url": i["url"]} for i in ddg_items],
        "used_web": len(ddg_items) > 0,
        "provider": "ddg-only",
        "rate_limited": False,
    }
