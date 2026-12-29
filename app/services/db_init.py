import os
import psycopg2
from dotenv import load_dotenv

load_dotenv(override=True)
DB_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5433/pla_db")


def init_k12_tables() -> None:
    conn = psycopg2.connect(DB_URL)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS k12_learner_mastery (
            id SERIAL PRIMARY KEY,
            student_id TEXT NOT NULL,
            grade TEXT NOT NULL,
            subject TEXT NOT NULL,
            chapter TEXT NOT NULL,
            mastery_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            attempts INTEGER NOT NULL DEFAULT 0,
            correct_attempts INTEGER NOT NULL DEFAULT 0,
            wrong_streak INTEGER NOT NULL DEFAULT 0,
            last_misconception TEXT DEFAULT '',
            next_review_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (student_id, grade, subject, chapter)
        );
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS k12_assessment_attempts (
            id SERIAL PRIMARY KEY,
            student_id TEXT NOT NULL,
            grade TEXT NOT NULL,
            subject TEXT NOT NULL,
            chapter TEXT NOT NULL,
            question TEXT NOT NULL,
            is_correct BOOLEAN NOT NULL,
            misconception TEXT DEFAULT '',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
    """)
    cur.execute("ALTER TABLE k12_learner_mastery ADD COLUMN IF NOT EXISTS last_misconception TEXT DEFAULT '';")
    cur.execute("ALTER TABLE k12_assessment_attempts ADD COLUMN IF NOT EXISTS misconception TEXT DEFAULT '';")
    conn.commit()
    cur.close()
    conn.close()
    print("K12 DB tables ready.")


if __name__ == "__main__":
    init_k12_tables()