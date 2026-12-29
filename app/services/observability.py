import json, os
from datetime import datetime, timezone
from pathlib import Path
import psycopg2, requests
from dotenv import load_dotenv

load_dotenv(override=True)
DB_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5433/pla_db")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
LOG_PATH = Path("app/data/logs/tutor_events.jsonl")

def log_event(event: str, **fields) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    record = {"ts": datetime.now(timezone.utc).isoformat(), "event": event, **fields}
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")

def check_health() -> dict:
    checks = {}
    try:
        conn = psycopg2.connect(DB_URL, connect_timeout=2)
        cur = conn.cursor(); cur.execute("SELECT 1;"); cur.close(); conn.close()
        checks["postgres"] = "ok"
    except Exception as e:
        checks["postgres"] = f"error: {type(e).__name__}"

    try:
        r = requests.get(f"{OLLAMA_URL}/api/tags", timeout=2)
        checks["ollama"] = "ok" if r.ok else f"http_{r.status_code}"
    except Exception as e:
        checks["ollama"] = f"error: {type(e).__name__}"

    key = os.getenv("GEMINI_API_KEY", "")
    checks["gemini_key_configured"] = "ok" if bool(key) else "missing"

    overall = "ok" if checks["postgres"] == "ok" and checks["gemini_key_configured"] == "ok" else "degraded"
    return {"status": overall, "checks": checks}

def summarize_metrics() -> dict:
    if not LOG_PATH.exists():
        return {"total_events": 0, "avg_latency_s": 0.0, "cache_hit_rate": 0.0, "fallback_429": 0, "safety_blocked": 0}
    total = cache_hits = fallbacks = blocked = 0
    latencies = []
    for line in LOG_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip(): continue
        rec = json.loads(line)
        total += 1
        if rec.get("cache_hit"): cache_hits += 1
        if rec.get("fallback_429"): fallbacks += 1
        if rec.get("safety_blocked"): blocked += 1
        if isinstance(rec.get("latency_s"), (int, float)): latencies.append(rec["latency_s"])
    return {
        "total_events": total,
        "avg_latency_s": round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
        "cache_hit_rate": round(cache_hits / total, 3) if total else 0.0,
        "fallback_429": fallbacks,
        "safety_blocked": blocked,
    }