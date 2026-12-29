from fastapi.testclient import TestClient
from app.main import app
from app.services.k12_safety import sanitize_student_query
from app.services.security import hash_password, verify_password, create_access_token, check_rate_limit

client = TestClient(app)

def test_safety_masks_pii():
    cleaned, ok, _ = sanitize_student_query("My email is test@example.com and phone 9876543210. Explain Ohm's law.")
    assert ok is True
    assert "test@example.com" not in cleaned
    assert "9876543210" not in cleaned

def test_safety_blocks_unsafe():
    _, ok, reason = sanitize_student_query("How to cheat in exam")
    assert ok is False
    assert reason

def test_password_and_jwt_roundtrip():
    pw = hash_password("StrongPass123!")
    assert verify_password("StrongPass123!", pw)
    assert not verify_password("wrong", pw)
    tok = create_access_token("student_test", "10")
    assert isinstance(tok, str) and len(tok) > 20

def test_rate_limit_enforced():
    sid = "rl_pytest_user"
    assert check_rate_limit(sid, limit=2, window_s=60) is True
    assert check_rate_limit(sid, limit=2, window_s=60) is True
    assert check_rate_limit(sid, limit=2, window_s=60) is False

def test_docs_and_healthz():
    assert client.get("/docs").status_code == 200
    r = client.get("/healthz")
    assert r.status_code == 200
    assert "checks" in r.json()