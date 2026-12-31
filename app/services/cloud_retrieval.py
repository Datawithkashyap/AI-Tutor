import os
import psycopg2
import requests

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5433/pla_db",
)
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")


def _get_query_embedding(query: str, timeout: float = 2.0):
    resp = requests.post(
        f"{OLLAMA_URL}/api/embeddings",
        json={"model": EMBED_MODEL, "prompt": query},
        timeout=timeout,
    )
    resp.raise_for_status()
    return resp.json()["embedding"]


def _keyword_fallback(cur, query: str, grade: str, subject: str, top_k: int):
    cur.execute(
        """
        SELECT id, grade, subject, chapter, source_file, chunk_text,
               ts_rank_cd(search_tsv, plainto_tsquery('simple', %s)) AS score
        FROM ncert_chunks
        WHERE (%s = '' OR grade = %s)
          AND (%s = '' OR subject ILIKE %s)
          AND search_tsv @@ plainto_tsquery('simple', %s)
        ORDER BY score DESC
        LIMIT %s;
        """,
        (query, grade, grade, subject, f"%{subject}%", query, top_k),
    )
    rows = cur.fetchall()
    return [
        {
            "id": r[0], "grade": r[1], "subject": r[2],
            "chapter": r[3], "source_file": r[4], "chunk_text": r[5],
            "score": float(r[6]), "retrieval_mode": "tsvector_fallback",
        }
        for r in rows
    ]


def retrieve_chunks(query: str, grade: str = "", subject: str = "", top_k: int = 5):
    conn = psycopg2.connect(DATABASE_URL)
    try:
        with conn.cursor() as cur:
            try:
                vec = _get_query_embedding(query)
                cur.execute(
                    """
                    SELECT id, grade, subject, chapter, source_file, chunk_text,
                           1 - (embedding <=> %s::vector) AS score
                    FROM ncert_chunks
                    WHERE (%s = '' OR grade = %s)
                      AND (%s = '' OR subject ILIKE %s)
                    ORDER BY embedding <=> %s::vector
                    LIMIT %s;
                    """,
                    (vec, grade, grade, subject, f"%{subject}%", vec, top_k),
                )
                rows = cur.fetchall()
                return [
                    {
                        "id": r[0], "grade": r[1], "subject": r[2],
                        "chapter": r[3], "source_file": r[4], "chunk_text": r[5],
                        "score": float(r[6]), "retrieval_mode": "pgvector_dense",
                    }
                    for r in rows
                ]
            except Exception:
                return _keyword_fallback(cur, query, grade, subject, top_k)
    finally:
        conn.close()
