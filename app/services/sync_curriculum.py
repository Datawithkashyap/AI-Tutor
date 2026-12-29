import json
import os
from pathlib import Path
import psycopg2
from dotenv import load_dotenv

load_dotenv(override=True)
DB_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5433/pla_db")
OUT_PATH = Path("app/data/curriculum.json")


def sync_curriculum() -> dict:
    conn = psycopg2.connect(DB_URL)
    cur = conn.cursor()
    cur.execute("""
        SELECT DISTINCT grade, subject, chapter
        FROM ncert_chunks
        WHERE grade IS NOT NULL AND subject IS NOT NULL AND chapter IS NOT NULL
        ORDER BY grade, subject, chapter;
    """)
    rows = cur.fetchall()
    cur.close()
    conn.close()

    catalog: dict[str, dict[str, list[str]]] = {}
    for grade, subject, chapter in rows:
        g, s, c = str(grade).strip(), str(subject).strip(), str(chapter).strip()
        catalog.setdefault(g, {}).setdefault(s, [])
        if c not in catalog[g][s]:
            catalog[g][s].append(c)

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(catalog, indent=2, ensure_ascii=False), encoding="utf-8")

    g_cnt = len(catalog)
    s_cnt = sum(len(v) for v in catalog.values())
    c_cnt = sum(len(chs) for v in catalog.values() for chs in v.values())
    print(f"Synced {g_cnt} grades | {s_cnt} subjects | {c_cnt} chapters -> {OUT_PATH}")
    return catalog


if __name__ == "__main__":
    sync_curriculum()