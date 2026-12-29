import base64, hashlib, hmac, os, time
from datetime import datetime, timedelta, timezone
import jwt, psycopg2
from dotenv import load_dotenv
from fastapi import Header, HTTPException

load_dotenv(override=True)
DB_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5433/pla_db")
JWT_SECRET = os.getenv("JWT_SECRET", "change-me-in-env-immediately")
JWT_ALG = "HS256"
REDIS_URL = os.getenv("REDIS_URL", "")
_RL_MEM: dict[str, list[float]] = {}

def _redis_client():
    if not REDIS_URL:
        return None
    try:
        import redis
        return redis.from_url(REDIS_URL, decode_responses=True, socket_timeout=1)
    except Exception:
        return None

_REDIS = _redis_client()

def init_users_table() -> None:
    conn = psycopg2.connect(DB_URL); cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS k12_users (
            id SERIAL PRIMARY KEY,
            student_id TEXT UNIQUE NOT NULL,
            display_name TEXT NOT NULL DEFAULT '',
            grade TEXT NOT NULL DEFAULT '10',
            password_hash TEXT NOT NULL,
            daily_quota INTEGER NOT NULL DEFAULT 50,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
    """)
    conn.commit(); cur.close(); conn.close()

def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return base64.b64encode(salt + dk).decode("ascii")

def verify_password(password: str, stored: str) -> bool:
    raw = base64.b64decode(stored.encode("ascii"))
    salt, dk_old = raw[:16], raw[16:]
    dk_new = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return hmac.compare_digest(dk_old, dk_new)

def create_access_token(student_id: str, grade: str = "10", hours: int = 24) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": student_id, "grade": grade, "iat": now, "exp": now + timedelta(hours=hours)}
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALG)

def get_current_student(authorization: str | None = Header(default=None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    token = authorization.split(" ", 1)[1].strip()
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

def check_rate_limit(student_id: str, limit: int = 20, window_s: int = 60) -> bool:
    key = f"rl:k12:{student_id}"
    if _REDIS:
        try:
            count = _REDIS.incr(key)
            if count == 1:
                _REDIS.expire(key, window_s)
            return count <= limit
        except Exception:
            pass
    now = time.time()
    hits = [t for t in _RL_MEM.get(key, []) if now - t < window_s]
    if len(hits) >= limit:
        _RL_MEM[key] = hits
        return False
    hits.append(now)
    _RL_MEM[key] = hits
    return True

def delete_student_data(student_id: str) -> dict:
    conn = psycopg2.connect(DB_URL); cur = conn.cursor()
    cur.execute("DELETE FROM k12_assessment_attempts WHERE student_id = %s;", (student_id,))
    a_del = cur.rowcount
    cur.execute("DELETE FROM k12_learner_mastery WHERE student_id = %s;", (student_id,))
    m_del = cur.rowcount
    cur.execute("DELETE FROM k12_users WHERE student_id = %s;", (student_id,))
    u_del = cur.rowcount
    conn.commit(); cur.close(); conn.close()
    return {"deleted_attempts": a_del, "deleted_mastery": m_del, "deleted_user": u_del}