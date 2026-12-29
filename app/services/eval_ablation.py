import json, os, time
from pathlib import Path
import psycopg2, requests
from dotenv import load_dotenv

load_dotenv(override=True)
DB_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5433/pla_db")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
EMBED_MODEL = os.getenv("EMBEDDING_MODEL", "nomic-embed-text")
GOLDEN = Path("app/data/golden_eval_set.json")

def _embed(text: str) -> str | None:
    try:
        r = requests.post(f"{OLLAMA_URL}/api/embed", json={"model": EMBED_MODEL, "input": f"search_query: {text}"}, timeout=15)
        r.raise_for_status()
        return "[" + ",".join(str(x) for x in r.json()["embeddings"][0]) + "]"
    except Exception:
        return None

def _recall(chunks: list[str], terms: list[str]) -> float:
    if not terms: return 1.0
    blob = " ".join(chunks).lower()
    return sum(1 for t in terms if t.lower() in blob) / len(terms)

def run_ablation() -> None:
    cases = json.loads(GOLDEN.read_text(encoding="utf-8"))
    conn = psycopg2.connect(DB_URL); cur = conn.cursor()
    d_rec, h_rec, d_lat, h_lat = [], [], [], []
    for c in cases:
        emb = _embed(c["question"])
        terms = c.get("must_contain_all", [])
        t0 = time.perf_counter()
        dense_ids, dense_txt = [], []
        if emb:
            cur.execute("SELECT id, chunk_text FROM ncert_chunks WHERE grade=%s AND subject ILIKE %s ORDER BY embedding <=> %s::vector ASC LIMIT 5;",
                        (c["grade"], f"%{c['subject']}%", emb))
            rows = cur.fetchall()
            dense_ids, dense_txt = [r[0] for r in rows], [r[1] for r in rows]
        d_lat.append(time.perf_counter() - t0)
        d_rec.append(_recall(dense_txt, terms))

        t1 = time.perf_counter()
        scores, docs = {}, {}
        for rk, (did, txt) in enumerate(zip(dense_ids, dense_txt), 1):
            scores[did] = scores.get(did, 0.0) + 1.0 / (60 + rk); docs[did] = txt
        cur.execute("SELECT id, chunk_text FROM ncert_chunks WHERE grade=%s AND subject ILIKE %s AND search_tsv @@ plainto_tsquery('simple', %s) LIMIT 5;",
                    (c["grade"], f"%{c['subject']}%", c["question"]))
        for rk, (did, txt) in enumerate(cur.fetchall(), 1):
            scores[did] = scores.get(did, 0.0) + 1.0 / (60 + rk); docs[did] = txt
        top = [docs[i] for i in sorted(scores, key=scores.get, reverse=True)[:5]]
        h_lat.append(time.perf_counter() - t1)
        h_rec.append(_recall(top, terms))

    cur.close(); conn.close()
    print("| Method | Avg Keyword Recall@5 | Avg Latency (ms) |")
    print("| :--- | :---: | :---: |")
    print(f"| Dense Only (pgvector) | {sum(d_rec)/len(d_rec)*100:.1f}% | {sum(d_lat)/len(d_lat)*1000:.0f} ms |")
    print(f"| Hybrid RRF (Dense + tsvector) | {sum(h_rec)/len(h_rec)*100:.1f}% | {sum(h_lat)/len(h_lat)*1000:.0f} ms |")

if __name__ == "__main__":
    run_ablation()