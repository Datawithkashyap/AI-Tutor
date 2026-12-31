import os
import psycopg2

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5433/pla_db",
)


def log_llm_call(
    endpoint: str,
    model_name: str,
    retrieval_mode: str,
    top_score: float,
    latency_ms: int,
    input_tokens: int = 0,
    output_tokens: int = 0,
    status: str = "ok",
    error_msg: str = "",
) -> bool:
    try:
        conn = psycopg2.connect(DATABASE_URL)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO k12_llm_logs
                      (endpoint, model_name, retrieval_mode, top_score,
                       latency_ms, input_tokens, output_tokens, status, error_msg)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s);
                    """,
                    (
                        endpoint, model_name, retrieval_mode, top_score,
                        int(latency_ms), int(input_tokens), int(output_tokens),
                        status, (error_msg or "")[:500],
                    ),
                )
            conn.commit()
            return True
        finally:
            conn.close()
    except Exception:
        return False
