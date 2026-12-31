import json
import statistics
import time
from pathlib import Path
from app.services.cloud_retrieval import retrieve_chunks, _keyword_fallback
import os, psycopg2

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5433/pla_db",
)
DATA_PATH = Path("app/data/eval_prompts_v2.jsonl")


def percentile(vals, p):
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, int(round((p / 100.0) * (len(s) - 1))))
    return s[idx]


def score_mode(rows, mode: str, top_k: int = 5):
    hits, rr_sum, lats = 0, 0.0, []
    conn = psycopg2.connect(DATABASE_URL)
    try:
        for row in rows:
            t0 = time.perf_counter()
            if mode == "hybrid_auto":
                chunks = retrieve_chunks(
                    row["query"], row.get("grade", ""), row.get("subject", ""), top_k
                )
            else:
                with conn.cursor() as cur:
                    chunks = _keyword_fallback(
                        cur, row["query"], row.get("grade", ""), row.get("subject", ""), top_k
                    )
            lats.append((time.perf_counter() - t0) * 1000.0)
            kw = row["expected_keyword"].lower()
            rank = next(
                (i + 1 for i, c in enumerate(chunks) if kw in c["chunk_text"].lower()),
                None,
            )
            if rank is not None:
                hits += 1
                rr_sum += 1.0 / rank
    finally:
        conn.close()
    n = max(1, len(rows))
    return {
        "mode": mode,
        "n": len(rows),
        "recall_at_5": round(hits / n, 3),
        "mrr": round(rr_sum / n, 3),
        "p50_ms": round(statistics.median(lats), 1) if lats else 0.0,
        "p95_ms": round(percentile(lats, 95), 1),
    }


if __name__ == "__main__":
    rows = [json.loads(line) for line in DATA_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    results = [score_mode(rows, "tsvector_only"), score_mode(rows, "hybrid_auto")]
    print(json.dumps(results, indent=2))
