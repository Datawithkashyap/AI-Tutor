import json
from unittest.mock import MagicMock, patch
import requests

from app.services.cloud_retrieval import retrieve_chunks
from app.services.llm_logger import log_llm_call


def parse_quiz_json_strict(raw_text: str):
    data = json.loads(raw_text)
    if not isinstance(data, list) or not data:
        raise ValueError("Quiz payload must be a non-empty list")
    for item in data:
        for key in ("question", "options", "answer", "explanation"):
            if key not in item:
                raise ValueError(f"Missing key: {key}")
    return data


def test_quiz_json_contract_valid():
    sample = json.dumps([{
        "question": "Which resource is exhaustible?",
        "options": ["Sunlight", "Coal", "Wind", "Air"],
        "answer": "Coal",
        "explanation": "Coal forms over millions of years and is limited.",
    }])
    parsed = parse_quiz_json_strict(sample)
    assert len(parsed) == 1
    assert parsed[0]["answer"] == "Coal"


def test_quiz_json_contract_rejects_broken():
    try:
        parse_quiz_json_strict('[{"question": "Incomplete"}]')
        assert False, "Expected ValueError"
    except ValueError:
        assert True


def test_cloud_retrieval_falls_back_when_ollama_down():
    fake_cur = MagicMock()
    fake_cur.fetchall.return_value = [
        (1, "8", "Science", "Coal and Petroleum", "ch5.pdf", "Coal is exhaustible.", 0.42)
    ]
    fake_conn = MagicMock()
    fake_conn.cursor.return_value.__enter__.return_value = fake_cur

    with patch("app.services.cloud_retrieval.psycopg2.connect", return_value=fake_conn), \
         patch("app.services.cloud_retrieval._get_query_embedding", side_effect=requests.ConnectionError("Ollama down")):
        res = retrieve_chunks("exhaustible resources", grade="8", subject="Science")

    assert len(res) == 1
    assert res[0]["retrieval_mode"] == "tsvector_fallback"


def test_llm_logger_never_crashes_on_db_error():
    with patch("app.services.llm_logger.psycopg2.connect", side_effect=RuntimeError("DB offline")):
        ok = log_llm_call("/api/v1/tutor/ask", "gemini-3.5-flash-lite", "tsvector_fallback", 0.5, 120)
    assert ok is False
