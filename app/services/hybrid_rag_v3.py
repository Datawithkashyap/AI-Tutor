import os, re
import psycopg2, requests
from dotenv import load_dotenv

load_dotenv(override=True)
DB_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5433/pla_db")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
EMBED_MODEL = os.getenv("EMBEDDING_MODEL", "nomic-embed-text")

def _embed_query(text: str) -> str | None:
    try:
        r = requests.post(
            f"{OLLAMA_URL}/api/embed",
            json={"model": EMBED_MODEL, "input": f"search_query: {text}"},
            timeout=15,
        )
        r.raise_for_status()
        vec = r.json()["embeddings"][0]
        return "[" + ",".join(str(x) for x in vec) + "]"
    except Exception:
        return None

def retrieve_rrf_with_citations(grade: str, subject: str, question: str, top_k: int = 5, rrf_k: int = 60) -> dict:
    emb_str = _embed_query(question)
    dense_rows, sparse_rows = [], []

    conn = psycopg2.connect(DB_URL); cur = conn.cursor()
    if emb_str:
        cur.execute("""
            SELECT id, chapter, source_file, chunk_text
            FROM ncert_chunks
            WHERE grade = %s AND subject ILIKE %s
            ORDER BY embedding <=> %s::vector ASC
            LIMIT 12;
        """, (str(grade), f"%{subject}%", emb_str))
        dense_rows = cur.fetchall()

    cur.execute("""
        SELECT id, chapter, source_file, chunk_text
        FROM ncert_chunks
        WHERE grade = %s AND subject ILIKE %s
          AND search_tsv @@ plainto_tsquery('simple', %s)
        LIMIT 12;
    """, (str(grade), f"%{subject}%", question))
    sparse_rows = cur.fetchall()
    cur.close(); conn.close()

    scores: dict[int, float] = {}
    docs: dict[int, tuple] = {}
    for rank, row in enumerate(dense_rows, start=1):
        scores[row[0]] = scores.get(row[0], 0.0) + 1.0 / (rrf_k + rank)
        docs[row[0]] = row
    for rank, row in enumerate(sparse_rows, start=1):
        scores[row[0]] = scores.get(row[0], 0.0) + 1.0 / (rrf_k + rank)
        docs[row[0]] = row

    # Lightweight lexical overlap reranker
    q_terms = set(re.findall(r"\w+", question.lower()))
    def _rerank(doc_id: int) -> float:
        text_low = docs[doc_id][3].lower()
        overlap = sum(1 for t in q_terms if len(t) > 2 and t in text_low)
        return scores[doc_id] + 0.004 * overlap

    top_ids = sorted(scores.keys(), key=_rerank, reverse=True)[:top_k]
    citations = []
    context_parts = []
    for i, did in enumerate(top_ids, start=1):
        _, ch, src, txt = docs[did]
        tag = f"[NCERT-{i}]"
        citations.append({"tag": tag, "grade": str(grade), "subject": subject, "chapter": ch, "source_file": src})
        context_parts.append(f"{tag} ({ch} · {src}):\n{txt[:700]}")

    return {"context": "\n\n---\n\n".join(context_parts), "citations": citations}